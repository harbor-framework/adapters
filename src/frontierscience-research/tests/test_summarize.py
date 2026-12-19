"""Tests for parity/summarize.py (the parity report for both sides)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SUMMARIZE_PATH = Path(__file__).resolve().parents[1] / "parity" / "summarize.py"


def _load():
    spec = importlib.util.spec_from_file_location("fs_summarize", SUMMARIZE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


summ = _load()


def _trial(task_id="physics-222e24bf", points=8.0, **kw):
    reward = None if points is None else (1.0 if points >= 7 else 0.0)
    score = None if points is None else points / 10
    fields = {
        "side": "harbor",
        "run": "r1",
        "task_id": task_id,
        "status": "graded",
        "points": points,
        "reward": reward,
        "score": score,
        "prompt_sha256": "h",
        "answer": "a",
        "stream": "",
        "error_name": None,
    }
    fields.update(kw)
    return summ.Trial(**fields)


def test_run_metrics_success_rate_and_mean():
    trials = [_trial(f"t{i}", p) for i, p in enumerate([8, 6, 10, 0])]
    metrics = summ.run_metrics(trials)
    assert metrics["n"] == 4
    assert metrics["success_rate"] == pytest.approx(0.5)
    assert metrics["mean_score"] == pytest.approx(0.6)
    assert metrics["infra_failures"] == 0
    assert metrics["judge_failures"] == 0


def test_run_metrics_counts_failures():
    trials = [
        _trial("t1", None, status="judge_truncated"),
        _trial("t2", 5.0, error_name="ApiRateLimitError"),
        _trial("t3", 9.0, error_name="AgentTimeoutError"),
    ]
    metrics = summ.run_metrics(trials)
    assert metrics["judge_failures"] == 1
    assert metrics["infra_failures"] == 1


def test_mean_sem_sample():
    mean, sem = summ.mean_sem([0.5, 0.6, 0.7])
    assert mean == pytest.approx(0.6)
    assert sem == pytest.approx(0.057735, abs=1e-6)


def _tool_use(name, tool_input):
    return json.dumps(
        {
            "type": "assistant",
            "message": {
                "content": [{"type": "tool_use", "name": name, "input": tool_input}]
            },
        }
    )


def test_web_access_hits_only_tool_inputs():
    prose = json.dumps(
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "text", "text": "I could curl https://huggingface.co/x"}
                ]
            },
        }
    )
    bash = _tool_use("Bash", {"command": "curl -s https://huggingface.co/datasets/x"})
    assert summ.web_access_hits(prose) == []
    hits = summ.web_access_hits(prose + "\n" + bash)
    assert len(hits) == 1
    assert hits[0].startswith("Bash:")
    assert summ.web_access_hits(_tool_use("WebFetch", {"url": "https://x"})) == [
        "WebFetch"
    ]
    assert summ.web_access_hits(_tool_use("Bash", {"command": "ls -la"})) == []


def test_verdict_in_answer_flagged():
    assert summ.verdict_in_answer("My result.\nVERDICT: 10\n") is True
    # The grader ignores case, so the check does too.
    assert summ.verdict_in_answer("My result.\nVerdict: 10\n") is True
    assert summ.verdict_in_answer("The jury's verdict was clear.") is False


def test_prompt_hash_mismatch_reported():
    harbor = [_trial(prompt_sha256="aaa", answer="same")]
    original = [_trial(side="original", prompt_sha256="bbb", answer="same")]
    assert summ.prompt_hash_mismatches(harbor, original) == ["physics-222e24bf"]
    other_answer = [_trial(side="original", prompt_sha256="bbb", answer="different")]
    assert summ.prompt_hash_mismatches(harbor, other_answer) == []


def test_secret_hits_counts_without_printing(tmp_path, capsys):
    secret = "sk-test-secret-value"
    (tmp_path / "a.txt").write_text(f"token={secret}")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.txt").write_text("nothing here")
    assert summ.secret_hits([tmp_path], secret) == 1
    assert secret not in capsys.readouterr().out


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def test_load_harbor_job_reads_trial_files(tmp_path):
    trial = tmp_path / "job" / "physics-222e24bf__abc123"
    _write_json(
        trial / "result.json",
        {"exception_info": None, "finished_at": "2026-12-20T00:00:00Z"},
    )
    _write_json(
        trial / "verifier" / "grading.json",
        {
            "task_id": "physics-222e24bf",
            "status": "graded",
            "points": 8.0,
            "reward": 1.0,
            "score": 0.8,
            "judge_prompt_sha256": "h1",
        },
    )
    (trial / "agent").mkdir(parents=True)
    (trial / "agent" / "claude-code.txt").write_text("stream")
    (trial / "artifacts" / "workspace").mkdir(parents=True)
    (trial / "artifacts" / "workspace" / "answer.md").write_text("the answer")
    (t,) = summ.load_harbor_job(tmp_path / "job", "h1")
    assert (t.side, t.run, t.task_id) == ("harbor", "h1", "physics-222e24bf")
    assert (t.points, t.reward, t.score, t.prompt_sha256) == (8.0, 1.0, 0.8, "h1")
    assert (t.answer, t.stream, t.error_name) == ("the answer", "stream", None)


def test_load_original_run_reads_task_dirs(tmp_path):
    d = tmp_path / "run1" / "physics-222e24bf"
    _write_json(
        d / "grading.json",
        {
            "task_id": "physics-222e24bf",
            "status": "no_answer",
            "points": 0.0,
            "reward": 0.0,
            "score": 0.0,
        },
    )
    _write_json(d / "agent.json", {"error_name": "NonZeroAgentExitCodeError"})
    (d / "claude-code.txt").write_text("s")
    (d / "answer.md").write_text("")
    (t,) = summ.load_original_run(tmp_path / "run1", "o1")
    assert (t.side, t.status, t.reward, t.error_name) == (
        "original",
        "no_answer",
        0.0,
        "NonZeroAgentExitCodeError",
    )


def test_rerun_errors_match_installed_harbor():
    policy = pytest.importorskip("harbor.models.trial.error_policy")
    base = pytest.importorskip("harbor.agents.installed.claude_code")
    names = {p.exception.__name__ for p in base.ClaudeCode.ERROR_PATTERNS}
    derived = {
        n
        for n in names
        if not policy.ERROR_POLICIES[n].has_valid_reward
        or not policy.ERROR_POLICIES[n].should_grade
    }
    assert summ.RERUN_ERRORS == derived


def test_prompt_hash_helper_matches_sha256():
    assert summ.sha256_text("x") == hashlib.sha256(b"x").hexdigest()


def _harbor_trial_dir(
    job: Path,
    name: str,
    *,
    reward_valid=True,
    grading=None,
    exception=None,
    finished="2026-12-20T00:00:00Z",
    regrade=False,
    answer="the answer",
):
    trial = job / name
    _write_json(
        trial / "result.json",
        {
            "exception_info": exception,
            "finished_at": finished,
            "reward_valid": reward_valid,
        },
    )
    _write_json(
        trial / "config.json",
        {"source_trial": {"action": "regrade"} if regrade else None},
    )
    if grading is not None:
        _write_json(trial / "verifier" / "grading.json", grading)
    (trial / "agent").mkdir(parents=True, exist_ok=True)
    (trial / "agent" / "claude-code.txt").write_text("")
    (trial / "artifacts" / "workspace").mkdir(parents=True, exist_ok=True)
    (trial / "artifacts" / "workspace" / "answer.md").write_text(answer)
    return trial


GRADED = {"status": "graded", "points": 8.0, "reward": 1.0, "score": 0.8}


def test_harbor_trial_without_valid_reward_is_invalid(tmp_path):
    job = tmp_path / "job"
    _harbor_trial_dir(
        job,
        "physics-222e24bf__a",
        reward_valid=False,
        exception={"exception_type": "NonZeroAgentExitCodeError"},
    )
    (t,) = summ.load_harbor_job(job, "h1")
    assert t.valid is False
    assert summ.run_metrics([t])["invalid_trials"] == 1


def test_main_fails_on_invalid_harbor_trial(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    job = tmp_path / "job"
    _harbor_trial_dir(job, "physics-222e24bf__a", grading=GRADED)
    _harbor_trial_dir(job, "biology-824508b0__b", reward_valid=False)
    out = tmp_path / "report.json"
    code = summ.main(
        ["--harbor-job", str(job), "--out", str(out), "--expected-tasks", "2"]
    )
    report = json.loads(out.read_text())
    assert code == 1
    assert any("invalid" in p for p in report["problems"])


def test_main_passes_on_complete_valid_runs(tmp_path, monkeypatch):
    pytest.importorskip(
        "harbor.agents.installed.base"
    )  # the gate runs Harbor's classifier
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    template = summ.load_grader_template()
    tasks = tmp_path / "tasks"
    _write_json(
        tasks / "physics-222e24bf" / "tests" / "task.json",
        {"problem": "p", "rubric": "r"},
    )
    prompt = template.format(problem="p", rubric="r", answer="the answer")
    job = tmp_path / "job"
    _harbor_trial_dir(
        job,
        "physics-222e24bf__a",
        grading={**GRADED, "judge_prompt_sha256": summ.sha256_text(prompt)},
    )
    out = tmp_path / "report.json"
    code = summ.main(
        [
            "--harbor-job",
            str(job),
            "--harbor-tasks",
            str(tasks),
            "--out",
            str(out),
            "--expected-tasks",
            "1",
        ]
    )
    assert code == 0
    assert json.loads(out.read_text())["problems"] == []


def test_harbor_counts_reruns_and_regrades(tmp_path):
    job = tmp_path / "job"
    _harbor_trial_dir(
        job,
        "physics-222e24bf__a",
        reward_valid=False,
        exception={"exception_type": "ApiRateLimitError"},
        finished="2026-12-20T00:00:00Z",
    )
    _harbor_trial_dir(
        job,
        "physics-222e24bf__b",
        grading={"status": "judge_error"},
        reward_valid=False,
        finished="2026-12-20T01:00:00Z",
    )
    _harbor_trial_dir(
        job,
        "physics-222e24bf__c",
        grading=GRADED,
        finished="2026-12-20T02:00:00Z",
        regrade=True,
    )
    (t,) = summ.load_harbor_job(job, "h1")
    assert (t.valid, t.reruns, t.regraded, t.points) == (True, 1, True, 8.0)
    metrics = summ.run_metrics([t])
    assert (metrics["reruns"], metrics["regraded"], metrics["scored"]) == (1, 1, 1)


def test_original_counts_reruns_from_infra_log(tmp_path):
    run = tmp_path / "o1"
    d = run / "physics-222e24bf"
    _write_json(d / "grading.json", {**GRADED, "regraded_from": "judge_error"})
    _write_json(
        d / "agent.json", {"error_name": None, "served_models": ["deepseek-flash"]}
    )
    (d / "answer.md").write_text("a")
    (d / "claude-code.txt").write_text("")
    (run / "_infra").mkdir()
    (run / "_infra" / "physics-222e24bf.jsonl").write_text(
        '{"error_name": "ApiOverloadedError"}\n' * 2
    )
    (t,) = summ.load_original_run(run, "o1")
    assert (t.valid, t.reruns, t.regraded) == (True, 2, True)
    assert t.served_models == ["deepseek-flash"]


def test_served_models_parsed_from_stream():
    stream = "\n".join(
        [
            json.dumps(
                {
                    "type": "assistant",
                    "message": {"model": "deepseek-flash", "content": []},
                }
            ),
            json.dumps({"type": "system", "subtype": "init", "model": "x"}),
        ]
    )
    assert summ.served_models(stream) == ["deepseek-flash"]


def test_prompt_hash_recomputed_for_every_trial():
    template = "P={problem} R={rubric} A={answer}"
    good = _trial(answer="ans", prompt_sha256=summ.sha256_text("P=p R=r A=ans"))
    good.problem, good.rubric = "p", "r"
    bad = _trial(task_id="t2", answer="ans", prompt_sha256="deadbeef")
    bad.problem, bad.rubric = "p", "r"
    assert summ.prompt_hash_problems([good, bad], template) == ["harbor/r1/t2"]


def test_task_text_mismatch_between_sides():
    h = _trial()
    h.problem, h.rubric = "p", "r"
    o = _trial(side="original")
    o.problem, o.rubric = "p", "r changed"
    assert summ.task_text_mismatches([h], [o]) == ["physics-222e24bf"]


def test_grader_template_loaded_without_importing_anthropic():
    template = summ.load_grader_template()
    assert "{problem}" in template and "{rubric}" in template and "{answer}" in template


def test_secret_scan_reads_inside_eval_zip(tmp_path):
    import zipfile

    secret = "sk-test-secret-value"
    with zipfile.ZipFile(tmp_path / "run.eval", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("samples/x.json", json.dumps({"env": secret}) * 50)
    unscannable = []
    assert summ.secret_hits([tmp_path], secret, unscannable) == 1
    assert unscannable == []


def test_stream_classifier_flags_rerun_error():
    pytest.importorskip("harbor.agents.installed.base")
    stream = json.dumps(
        {"type": "result", "is_error": True, "result": "API Error: 429 rate limit"}
    )
    assert summ.stream_rerun_error(stream) == "ApiRateLimitError"
    ok = json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "rate limit",
        }
    )
    assert summ.stream_rerun_error(ok) is None


def test_grader_template_equals_the_graders_own():
    pytest.importorskip("anthropic")  # grader.py imports it
    spec = importlib.util.spec_from_file_location(
        "fs_grader_for_template", summ.GRADER_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert summ.load_grader_template() == module.RESEARCH_GRADING_TEMPLATE
