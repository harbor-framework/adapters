"""No external calls. Exercise interruption, provenance, and paid-run guards."""

import asyncio
import json
from types import SimpleNamespace as NS

import pytest
from generate_upstream import prediction
from summarize_parity import ParityError, load_upstream


def test_filtered_or_truncated_blanks_are_not_successes(tmp_path):
    for reason in ("length", "content_filter", None):
        reply = NS(
            choices=[NS(message=NS(content="", refusal=None), finish_reason=reason)]
        )
        row = prediction({"id": "validation_0"}, reply)
        with pytest.raises(ParityError):
            load_upstream(tmp_path, [row], True)


def test_resume_and_reordered_judging(tmp_path, monkeypatch):
    import threading

    import evaluate_upstream as ev
    from checkpoint import checkpoint

    calls = []
    ready = threading.Event()

    def judge(client, model, message, schema):
        calls.append(message)
        if message == "a":
            assert ready.wait(2)
        if message == "b" and calls.count("b") == 1:
            ready.set()
            raise ev.verifier.JudgeError("timeout")
        if message == "c":
            raise ev.verifier.VerdictError("refused")
        return {"correct": message == "a", "extracted_answer": message}

    monkeypatch.setattr(ev.verifier, "openai_judge", judge)
    fake = NS(generate_from_openai_chat_completion_structured_format=None)

    async def score(examples, client):
        results = await fake.generate_from_openai_chat_completion_structured_format(
            messages=[r["response"] for r in examples],
            structured_format=NS,
            max_tokens=128,
        )
        return 0, [
            dict(row, correct=out.correct if out else False)
            for row, out in zip(examples, results, strict=True)
        ]

    fake.get_acc_async = score
    data = [{"id": i, "response": i} for i in "abc"]
    out = tmp_path / "test.json"

    def run(resume):
        with checkpoint(out, {"round": "1"}, resume) as state:
            return asyncio.run(ev.evaluate(fake, data, None, state=state, workers=2))

    assert [x["judge_error"] for x in run(False)] == [None, "judge_error", "refused"]
    assert [x["judge_error"] for x in run(True)] == [None, None, "refused"]
    assert sorted(calls) == list("abbc")
    with (
        pytest.raises(ValueError, match="changed"),
        checkpoint(out, {"round": "2"}, True),
    ):
        pass


def test_strict_parity_requires_matching_judges_and_distinct_rounds(tmp_path):
    from summarize_parity import comparable_runs

    info = {
        "judge_model": "mini",
        "judge_endpoint": "https://example.org/v1",
        "frames": 32,
        "prompt": "cot",
        "terminal_as_zero": False,
    }
    opts = dict(info, judge="openai", judge_base_url="https://EXAMPLE.org/v1/")
    (tmp_path / "manifest.json").write_text(
        json.dumps({"identity": {"options": opts}, "tasks": {"q-1": {}}})
    )
    originals = []
    jobs = []
    for i in ["1", "2"]:
        job = tmp_path / i
        trial = job / "q-1__abc"
        (trial / "verifier").mkdir(parents=True)
        row = dict(
            info,
            id="q_1",
            response="A",
            finish_reason="stop",
            correct=True,
            agent_model="video",
            generation_failed=False,
            round=i,
        )
        path = tmp_path / f"{i}.json"
        path.write_text(json.dumps([row]))
        detail = trial / "verifier/judge_result.json"
        detail.write_text(
            json.dumps(dict(info, id="q_1", status="correct", judge="mini"))
        )
        (trial / "result.json").write_text(
            json.dumps(
                {
                    "task_name": "mmvu/q-1",
                    "config": {"agent": {"model_name": "openai/video"}},
                    "reward_valid": True,
                    "verifier_result": {"rewards": {"reward": 1}},
                }
            )
        )
        originals.append(path)
        jobs.append(job)
    assert comparable_runs(tmp_path, originals, jobs, False)["tasks"] == 1
    with pytest.raises(ParityError, match="duplicate round"):
        comparable_runs(tmp_path, [originals[0]] * 2, jobs, False)
    for field in ("judge_model", "judge_endpoint"):
        detail.write_text(
            json.dumps(
                dict(info, id="q_1", status="correct", judge="mini") | {field: "wrong"}
            )
        )
        with pytest.raises(ParityError, match="mismatched judge"):
            comparable_runs(tmp_path, originals, jobs, False)

    trial_result = trial / "result.json"
    summary = json.loads(trial_result.read_text())
    summary["verifier_result"]["rewards"]["reward"] = 0
    trial_result.write_text(json.dumps(summary))
    for status in ("missing_submission", "empty_submission"):
        detail.write_text(json.dumps(dict(info, id="q_1", status=status, judge=None)))
        with pytest.raises(ParityError):
            comparable_runs(tmp_path, originals, jobs, True)
    (trial / "agent").mkdir()
    (trial / "agent/mmvu_generation.json").write_text(
        json.dumps({"id": "q_1", "generation_failed": False, "finish_reason": "stop"})
    )
    assert comparable_runs(tmp_path, originals, jobs, True)["harbor"]["mean"] == 50
    detail.write_text(
        json.dumps(dict(info, id="q_1", status="invalid_submission", judge=None))
    )
    assert comparable_runs(tmp_path, originals, jobs, False)["harbor"]["mean"] == 50


def test_missing_credentials_leave_no_target(tmp_path, monkeypatch):
    import sys

    import evaluate_upstream

    monkeypatch.delenv("MMVU_JUDGE_API_KEY", raising=False)
    out = tmp_path / "results"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate",
            "--round",
            "1",
            "--output_dir",
            str(tmp_path),
            "--eval_dir",
            str(out),
        ],
    )
    with pytest.raises(SystemExit):
        evaluate_upstream.main()
    assert not out.exists()


def test_checkpoint_exclusive_and_bound_to_answers(tmp_path):
    from checkpoint import checkpoint, digest

    target = tmp_path / "answers.json"
    options = {"round": "1", "inputs": digest(["foo"])}
    with checkpoint(target, options, False) as state:
        state.save("one", {"text": "ok"})
        with pytest.raises(BlockingIOError), checkpoint(target, options, True):
            pass
    with (
        pytest.raises(ValueError, match="changed"),
        checkpoint(target, dict(options, inputs=digest(["bar"])), True),
    ):
        pass
    with checkpoint(target, options, True) as resumed:
        assert resumed.get("one") == {"text": "ok"}
