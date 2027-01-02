"""Result aggregation on small synthetic results. None of these are real scores."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import evaluate_upstream
import pytest
import run_validation
import summarize_parity
from generate_upstream import prediction


def write_job(root: Path, rewards: dict[str, dict | None]) -> Path:
    root.mkdir(parents=True)
    for name, value in rewards.items():
        trial = root / f"{name}__abc"
        trial.mkdir()
        result = {
            "task_name": f"org/{name}",
            "verifier_result": {"rewards": value} if value else None,
            "reward_valid": bool(value),
            "exception_info": None
            if value
            else {
                "exception_type": "RewardFileNotFoundError",
                "exception_message": "x",
            },
        }
        (trial / "result.json").write_text(json.dumps(result), encoding="utf-8")
    return root


def test_mean_sample_sem_and_overlap():
    original = [{"a": 1.0, "b": 0.0}, {"a": 1.0, "b": 1.0}]
    harbor = [{"a": 0.0, "b": 1.0}, {"a": 1.0, "b": 0.0}]
    report = summarize_parity.summarize(original, harbor, "reward")
    assert report["original"]["runs"] == [50.0, 100.0]
    assert report["original"]["summary"] == "75.00 ± 25.00"
    assert report["harbor"]["summary"] == "50.00 ± 0.00"
    assert report["ranges_overlap"] is True
    assert report["largest_task_gaps"] == {"a": -0.5}


def test_disjoint_ranges_do_not_overlap():
    report = summarize_parity.summarize(
        [{"a": 1.0}, {"a": 0.9}], [{"a": 0.8}, {"a": 0.7}], "reward"
    )
    assert report["ranges_overlap"] is False


def test_refuses_incomparable_runs(tmp_path: Path):
    with pytest.raises(summarize_parity.ParityError, match="two runs"):
        summarize_parity.summarize([{"a": 1.0}], [{"a": 1.0}, {"a": 1.0}], "reward")
    runs = [{"a": 1.0}, {"a": 1.0}]
    with pytest.raises(summarize_parity.ParityError, match="different tasks"):
        summarize_parity.summarize(runs, [{"a": 1.0}, {"b": 1.0}], "reward")
    job = write_job(tmp_path / "job", {"a": {"reward": 1.0}, "b": None})
    with pytest.raises(summarize_parity.ParityError, match="no valid 'reward' score"):
        summarize_parity.load_run(job, "reward")
    with pytest.raises(summarize_parity.ParityError, match="no trials"):
        summarize_parity.load_run(write_job(tmp_path / "x", {}), "reward")


def test_a_score_that_harbor_marks_invalid_is_not_used(tmp_path: Path):
    """Harbor keeps the rewards when a later error makes them invalid."""
    job = write_job(tmp_path / "job", {"a": {"reward": 1.0}})
    path = job / "a__abc/result.json"
    result = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(result | {"reward_valid": False}), encoding="utf-8")
    with pytest.raises(summarize_parity.ParityError, match="no valid 'reward' score"):
        summarize_parity.load_run(job, "reward")
    report = run_validation.summarize("oracle", ["a"], run_validation.collect(job), [])
    assert report["counts"]["error"] == 1


def test_overlap_is_not_decided_on_rounded_means():
    original = {f"t{index}": float(index < 145) for index in range(290)}
    harbor = original | {"t200": 0.01}
    report = summarize_parity.summarize([original] * 2, [harbor] * 2, "reward")
    assert report["original"]["runs"] == [50.0, 50.0]
    assert report["harbor"]["runs"] == [50.003448, 50.003448]
    assert report["original"]["summary"] == report["harbor"]["summary"]
    assert report["ranges_overlap"] is False


def test_loads_jobs_and_files(tmp_path: Path):
    job = write_job(tmp_path / "job", {"a": {"reward": 0.5, "task_success": 0.0}})
    assert summarize_parity.load_run(job, "reward") == {"a": 0.5}
    assert summarize_parity.load_run(job, "task_success") == {"a": 0.0}
    path = tmp_path / "run.json"
    path.write_text(json.dumps({"a": 1, "b": {"reward": 0}}), encoding="utf-8")
    assert summarize_parity.load_run(path, "reward") == {"a": 1.0, "b": 0.0}


def test_validation_separates_scores_errors_and_missing_trials(tmp_path: Path):
    rewards = {"good": {"reward": 1.0}, "low": {"reward": 0.4}, "broken": None}
    trials = run_validation.collect(write_job(tmp_path / "job", rewards))
    names = ["broken", "good", "low", "missing"]
    report = run_validation.summarize(
        "oracle", names, trials, ["harbor", "run", "-p", "data/{task}"]
    )
    assert report["counts"] == {
        "expected": 1,
        "other_score": 1,
        "error": 1,
        "not_run": 1,
    }
    kinds = {item["task"]: item["kind"] for item in report["deviations"]}
    assert kinds == {"broken": "error", "low": "other_score", "missing": "not_run"}
    assert report["deviations"][0]["rerun"] == "harbor run -p data/broken"


def test_loads_the_output_of_the_upstream_evaluation(tmp_path: Path):
    path = tmp_path / "gpt-4o_32frame.json"
    rows = [
        {"id": "validation_0", "response": "x", "extracted_answer": "A"},
        {"id": "validation_1", "response": "y", "extracted_answer": "B"},
    ]
    rows = [row | {"correct": row["extracted_answer"] == "A"} for row in rows]
    path.write_text(json.dumps(rows), encoding="utf-8")
    run = summarize_parity.load_run(path, "reward")
    assert run == {"validation-0": 1.0, "validation-1": 0.0}


def test_empty_upstream_responses_need_one_rule(tmp_path: Path):
    rows = [
        {"id": "validation_0", "response": " ", "extracted_answer": "A"},
        {"id": "validation_1", "response": "", "extracted_answer": "A"},
        {"id": "validation_2", "response": "x", "extracted_answer": "A"},
    ]
    rows = [
        row | {"correct": True, "generation_failed": False, "finish_reason": "stop"}
        for row in rows
    ]
    # A real verdict may have no extraction.
    rows.append(
        {
            "id": "validation_3",
            "judge_failed": False,
            "response": "y",
            "extracted_answer": "",
            "correct": False,
        }
    )
    path = tmp_path / "gpt-4o_32frame.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    with pytest.raises(summarize_parity.ParityError, match="2 empty responses, 2 of"):
        summarize_parity.load_run(path, "reward")
    run = summarize_parity.load_run(path, "reward", empty_as_zero=True)
    assert list(run.values()) == [0.0, 0.0, 1.0, 0.0]


def test_empty_as_zero_needs_no_judge_verdict(tmp_path: Path):
    row = {
        "id": "val_1",
        "response": "",
        "correct": False,
        "extracted_answer": "",
        "judge_failed": True,
        "generation_failed": False,
        "finish_reason": "stop",
    }
    assert summarize_parity.load_upstream(tmp_path, [row], True) == {"val-1": 0.0}


def test_mock_scores_cannot_enter_a_parity_report(tmp_path: Path):
    rewards: dict[str, dict | None] = {
        "validation-0": {"reward": 1.0, "judge_is_mock": 1.0}
    }
    job = write_job(tmp_path / "job", rewards)
    with pytest.raises(summarize_parity.ParityError, match="mock judge"):
        summarize_parity.load_run(job, "reward")


@pytest.mark.parametrize("other_id", ["validation_1", "validation-1"])
@pytest.mark.parametrize("correct", [True, False])
def test_duplicate_upstream_ids(tmp_path: Path, other_id: str, correct: bool):
    row = {
        "id": "validation_1",
        "response": "A",
        "extracted_answer": "A",
        "correct": correct,
    }
    rows = [row, dict(row, id=other_id, correct=not correct)]
    with pytest.raises(
        summarize_parity.ParityError, match="duplicate task validation-1"
    ):
        summarize_parity.load_upstream(tmp_path, rows, False)


@pytest.mark.parametrize("response", ["", " ", None, "A"])
def test_generation_status_before_flattening(tmp_path: Path, response):
    example = {"id": "val_1"}
    message = SimpleNamespace(content=response, refusal=None)
    reply = SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason="stop")]
    )
    row = prediction(example, reply)
    assert row["generation_failed"] is False
    for invalid in [
        prediction(example, None),
        prediction(example, SimpleNamespace(choices=[])),
        dict(example, response=""),
        dict(row, generation_failed=True),
    ]:
        with pytest.raises(summarize_parity.ParityError, match="rerun IDs.*val-1"):
            summarize_parity.load_upstream(tmp_path, [invalid], True)


def test_record_failures_before_upstream_converts_them_to_misses(
    tmp_path: Path, monkeypatch
):
    evaluator = SimpleNamespace(
        generate_from_openai_chat_completion_structured_format=None
    )

    async def get_acc_async(examples, client):
        outputs = (
            await evaluator.generate_from_openai_chat_completion_structured_format(
                messages=[row["response"] for row in examples],
                structured_format=SimpleNamespace,
                max_tokens=128,
                engine_name="gpt-4o",
            )
        )
        assert outputs[1] is None
        return 0.0, [
            {
                "id": row["id"],
                "response": row["response"],
                "extracted_answer": "",
                "correct": False,
            }
            for row in examples
        ]

    def judge(client, model, message, schema):
        assert model == "custom"
        if message == "y":
            raise evaluate_upstream.verifier.VerdictError("truncated")
        assert message == "x"
        return {"extracted_answer": "", "correct": False}

    evaluator.get_acc_async = get_acc_async
    monkeypatch.setattr(evaluate_upstream.verifier, "openai_judge", judge)
    examples = [
        {"id": "val_1", "response": "x"},
        {"id": "val_2", "response": "y"},
        {"id": "val_3", "response": "", "generation_failed": True},
        {
            "id": "val_4",
            "response": "",
            "generation_failed": False,
            "finish_reason": "stop",
        },
    ]
    rows = asyncio.run(evaluate_upstream.evaluate(evaluator, examples, None, "custom"))
    assert rows[2]["generation_failed"] is True
    assert rows[1]["judge_error"] == "truncated"
    assert summarize_parity.load_upstream(tmp_path, rows[3:], True) == {"val-4": 0.0}
    rows = rows[:2]
    assert [row["judge_failed"] for row in rows] == [False, True]
    assert summarize_parity.load_upstream(tmp_path, rows[:1], False) == {"val-1": 0.0}
    with pytest.raises(summarize_parity.ParityError, match="verdicts for .*val-2"):
        summarize_parity.load_upstream(tmp_path, rows, True)


def test_ambiguous_legacy_miss_needs_review(tmp_path: Path):
    row = {"id": "val_1", "response": "x", "extracted_answer": "", "correct": False}
    with pytest.raises(summarize_parity.ParityError, match="unresolved.*val-1"):
        summarize_parity.load_upstream(tmp_path, [row], False)


def test_judge_controls_preserve_archived_gold(tmp_path: Path, capsys):
    from check_judge import prepare, report

    data = tmp_path / "source/data"
    data.mkdir(parents=True)
    rows = [
        {"id": "validation_0", "question_type": "open-ended", "answer": "Dolly Zoom"},
        {"id": "validation_1", "question_type": "multiple-choice", "answer": "A"},
    ]
    (data / "validation.json").write_text(json.dumps(rows))
    archived = {
        "id": "validation_0",
        "question": "old",
        "choices": {},
        "response": "x",
        "ground_truth_answer": "old answer",
        "correct": True,
    }
    published = tmp_path / "published.json"
    published.write_text(json.dumps([archived, dict(archived, response="")]))
    inputs = tmp_path / "inputs"
    prepare(data.parent, published, inputs)
    historical = json.loads((inputs / "historical.json").read_text())
    assert len(historical) == 1 and historical[0]["answer"] == "old answer"
    results = tmp_path / "results"
    results.mkdir()
    for path in inputs.glob("*.json"):
        examples = json.loads(path.read_text())
        if path.stem == "negative":
            assert all(
                row["response"] and row["response"] != row["answer"] for row in examples
            )
        (results / path.name).write_text(
            json.dumps(
                [
                    dict(row, judge_failed=False, correct=path.stem != "negative")
                    for row in examples
                ]
            )
        )
    report(inputs, results)
    assert "historical agreement 1 / 1" in capsys.readouterr().out

    wrong = json.loads((inputs / "negative.json").read_text())
    (results / "negative.json").write_text(
        json.dumps([dict(x, correct=True, judge_failed=False) for x in wrong])
    )
    with pytest.raises(ValueError, match="failed controls"):
        report(inputs, results)

    verdicts = json.loads((results / "historical.json").read_text())
    verdicts[0].update(judge_failed=True, judge_error="truncated")
    (results / "historical.json").write_text(json.dumps(verdicts))
    with pytest.raises(ValueError, match="failed controls"):
        report(inputs, results)
    assert "historical unresolved 1" in capsys.readouterr().out
