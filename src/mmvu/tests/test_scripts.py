"""Result aggregation on small synthetic results. None of these are real scores."""

from __future__ import annotations

import json
from pathlib import Path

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


def test_empty_upstream_responses_need_one_rule(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    rows = [
        {"id": "validation_0", "response": " ", "extracted_answer": "A"},
        {"id": "validation_1", "response": None, "extracted_answer": "A"},
        {"id": "validation_2", "response": "x", "extracted_answer": "A"},
    ]
    rows = [row | {"correct": True} for row in rows]
    # Upstream writes this row when the judge call failed.
    rows.append(
        {
            "id": "validation_3",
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
    assert "['validation-3']" in capsys.readouterr().err


def test_mock_scores_cannot_enter_a_parity_report(tmp_path: Path):
    rewards: dict[str, dict | None] = {
        "validation-0": {"reward": 1.0, "judge_is_mock": 1.0}
    }
    job = write_job(tmp_path / "job", rewards)
    with pytest.raises(summarize_parity.ParityError, match="mock judge"):
        summarize_parity.load_run(job, "reward")
