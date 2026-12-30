"""Result aggregation on small synthetic results. None of these are real scores."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import compare_graders
import pytest
import run_validation
import summarize_parity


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


def test_loads_an_upstream_run(tmp_path: Path):
    """One run has one ``summary.json`` for each upstream suite."""
    rows = {
        "general": [
            {
                "task_id": "001-a",
                "status": "timeout",
                "outcome_score": 0.5,
                "task_success": False,
            },
            {"task_id": "002-b", "status": "not_selected", "outcome_score": None},
        ],
        "multimodal": [
            {
                "task_id": "001-a",
                "status": "completed",
                "outcome_score": 1,
                "task_success": True,
            }
        ],
    }
    for suite, tasks in rows.items():
        path = tmp_path / "run" / suite / "summary.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
    run = summarize_parity.load_run(tmp_path / "run", "reward")
    assert run == {"general-001-a": 0.5, "multimodal-001-a": 1.0}
    run = summarize_parity.load_run(tmp_path / "run", "task_success")
    assert run == {"general-001-a": 0.0, "multimodal-001-a": 1.0}


@pytest.mark.parametrize("score", [None, 1.0])
@pytest.mark.parametrize("status", ["infrastructure_error", "running", "queued"])
def test_only_scoreable_upstream_trials_count(
    tmp_path: Path, status: str, score: float | None
):
    """Upstream keeps the number of a trial that failed after grading."""
    path = tmp_path / "run/general/summary.json"
    path.parent.mkdir(parents=True)
    row = {
        "task_id": "001-a",
        "status": status,
        "outcome_score": score,
        "task_success": None if score is None else True,
    }
    path.write_text(json.dumps({"tasks": [row]}), encoding="utf-8")
    with pytest.raises(summarize_parity.ParityError, match="no valid 'reward' score"):
        summarize_parity.load_run(tmp_path / "run", "reward")


def test_comparison_ignores_an_archive_planted_by_the_agent(tmp_path: Path):
    job = write_job(tmp_path / "job", {"a": {"reward": 0.0}})
    paths = [
        job / "a__abc/artifacts" / name / "submission.tar.gz"
        for name in ("logs/artifacts", "var/lib/harness-bench")
    ]
    for path in paths:
        path.parent.mkdir(parents=True)
        path.write_text("x")
    found = compare_graders.job_submissions([job], {"a"})
    assert found == [("a", "job:job", paths[1])]


def test_compare_requires_submissions(monkeypatch, capsys):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "compare_graders.py",
            "--source-dir",
            ".",
            "--dataset",
            ".",
            "--output",
            "out.json",
        ],
    )
    with pytest.raises(SystemExit) as exc:
        compare_graders.main()
    assert exc.value.code == 2
    assert "--modes or --jobs" in capsys.readouterr().err


def test_combined_overlap_can_hide_disjoint_suites():
    original = [
        {"general-a": 0.0, "general-b": 0.0, "multimodal-a": 1.0},
        {"general-a": 1.0, "general-b": 0.0, "multimodal-a": 1.0},
    ]
    harbor = [{"general-a": 1.0, "general-b": 1.0, "multimodal-a": 0.0}] * 2
    report = summarize_parity.summarize(original, harbor, "reward")
    assert report["ranges_overlap"]
    suites = report["suites"]
    assert suites["general"]["original"]["summary"] == "25.00 ± 25.00"
    assert suites["general"]["harbor"]["mean"] == 100
    assert suites["multimodal"]["original"]["mean"] == 100
    assert suites["multimodal"]["harbor"]["mean"] == 0
    assert not suites["general"]["ranges_overlap"]
    assert not suites["multimodal"]["ranges_overlap"]


def test_duplicate_selected_task_is_rejected(tmp_path: Path):
    path = tmp_path / "general/summary.json"
    path.parent.mkdir()
    row = {
        "task_id": "a",
        "status": "completed",
        "outcome_score": 1,
        "task_success": True,
    }
    path.write_text(json.dumps({"tasks": [row, row]}))
    with pytest.raises(summarize_parity.ParityError, match="duplicate task general-a"):
        summarize_parity.load_run(tmp_path, "reward")


def test_unresolved_semantic_judge_cannot_enter_parity(tmp_path: Path):
    job = write_job(
        tmp_path / "job", {"general-a": {"reward": 0.7, "semantic_judge_unresolved": 1}}
    )
    with pytest.raises(summarize_parity.ParityError, match="general-a.*unresolved"):
        summarize_parity.load_run(job, "reward")


def test_two_failed_graders_do_not_match():
    row = compare_graders.compare(
        {"infrastructure_error": "OOM"}, {"infrastructure_error": "missing module"}
    )
    assert not row["match"]


def test_contract_failure_explains_a_mismatch():
    failure = {"oracle_contract_failure": True}
    row = compare_graders.compare(failure, failure)
    assert not row["match"]
    assert row["original_error"] == row["harbor_error"] == "oracle_contract_failure"


@pytest.mark.parametrize("with_reference", [True, False])
def test_upstream_judge_error_invalidates_the_deterministic_score(
    tmp_path: Path, with_reference: bool
):
    suite = tmp_path / "general"
    record = suite / "tasks/a/result.json"
    record.parent.mkdir(parents=True)
    task = {
        "task_id": "a",
        "status": "completed",
        "outcome_score": 0.7,
        "task_success": False,
    }
    if with_reference:
        task["result_path"] = "/old/run/tasks/a/result.json"
    (suite / "summary.json").write_text(json.dumps({"tasks": [task]}))
    with pytest.raises(summarize_parity.ParityError, match="missing task record"):
        summarize_parity.load_run(tmp_path, "reward")
    record.write_text(
        json.dumps({"task_id": "a", "semantic_judge": {"status": "error"}})
    )
    with pytest.raises(summarize_parity.ParityError, match="unresolved"):
        summarize_parity.load_run(tmp_path, "reward")
    record.write_text(
        json.dumps({"task_id": "a", "semantic_judge": {"status": "skipped"}})
    )
    assert summarize_parity.load_run(tmp_path, "reward") == {"general-a": 0.7}
    assert summarize_parity.load_run(tmp_path, "task_success") == {"general-a": 0.0}
