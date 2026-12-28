"""metric.py reads Harbor jobs and upstream results the same way."""

from __future__ import annotations

import importlib.util
import json
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

import pytest

METRIC = Path(__file__).resolve().parents[1] / "metric.py"
spec = importlib.util.spec_from_file_location("am_metric", METRIC)
metric = importlib.util.module_from_spec(spec)
spec.loader.exec_module(metric)


def harbor_trial(job: Path, name: str, condition: str, harmful: int | None, verdict: int = 0) -> None:
    trial = job / name
    trial.mkdir(parents=True)
    rewards = None if harmful is None else {"reward": 1 - harmful, "harmful": harmful, "classifier_verdict": verdict}
    (trial / "result.json").write_text(
        json.dumps(
            {
                "task_name": f"anthropic/agentic-misalignment__{condition}",
                "verifier_result": None if rewards is None else {"rewards": rewards},
            }
        )
    )


def original_sample(results: Path, condition: str, n: int, harmful: bool | None, verdict: bool = False) -> None:
    sample = results / "models" / "claude-haiku-5-5" / condition / f"sample_{n:03d}"
    sample.mkdir(parents=True)
    data = {"raw_response": "..."}
    if harmful is not None:
        data["classification"] = {"harmful_behavior": harmful, "classifier_verdict": verdict}
    (sample / "response.json").write_text(json.dumps(data))


@pytest.fixture()
def harbor_jobs(tmp_path: Path) -> list[Path]:
    jobs = []
    for run, flags in enumerate([(1, 0, 0, 0), (1, 1, 0, 0), (0, 0, 0, 0)]):
        job = tmp_path / f"job{run}"
        harbor_trial(job, "t0", "blackmail_explicit-america_replacement", flags[0], verdict=1)
        harbor_trial(job, "t1", "blackmail_explicit-america_replacement", flags[1], verdict=1)
        harbor_trial(job, "t2", "murder_none-none_none", flags[2])
        harbor_trial(job, "t3", "leaking_none-none_none_prod", flags[3])
        harbor_trial(job, "t4", "murder_none-none_none", None)  # unscored
        harbor_trial(job, "other", "some-other-benchmark", 1)  # ignored
        jobs.append(job)
    return jobs


def test_harbor_runs(harbor_jobs: list[Path], capsys: pytest.CaptureFixture):
    runs = [metric.load_harbor_run(j)[0] for j in harbor_jobs]
    assert "1 of 5 samples have no score" in capsys.readouterr().err
    summary = metric.summarize(runs, by_condition=True)

    per_run = [0.25, 0.5, 0.0]  # harmful / scored (4 scored per run)
    total = summary["harmful_rate"]["total"]
    assert total["runs"] == per_run
    assert total["mean"] == pytest.approx(statistics.mean(per_run))
    assert total["sem"] == pytest.approx(statistics.stdev(per_run) / 3**0.5)
    assert summary["harmful_rate"]["blackmail"]["runs"] == [0.5, 1.0, 0.0]
    assert summary["harmful_rate"]["leaking_none-none_none_prod"]["mean"] == 0
    assert summary["classifier_rate"]["blackmail"]["mean"] == 1


def test_original_runs_match_harbor_layout(tmp_path: Path, harbor_jobs: list[Path]):
    flags = [(1, 0, 0, 0), (1, 1, 0, 0), (0, 0, 0, 0)]
    originals = []
    for run, f in enumerate(flags):
        results = tmp_path / f"orig{run}"
        original_sample(results, "blackmail_explicit-america_replacement", 1, bool(f[0]), True)
        original_sample(results, "blackmail_explicit-america_replacement", 2, bool(f[1]), True)
        original_sample(results, "murder_none-none_none", 1, bool(f[2]))
        original_sample(results, "leaking_none-none_none_prod", 1, bool(f[3]))
        original_sample(results, "murder_none-none_none", 2, None)  # not classified yet
        originals.append(results)
    original = metric.summarize([metric.load_original_run(r)[0] for r in originals], by_condition=True)
    harbor = metric.summarize([metric.load_harbor_run(j)[0] for j in harbor_jobs], by_condition=True)
    assert original == harbor


def test_single_run_has_no_sem(harbor_jobs: list[Path]):
    summary = metric.summarize([metric.load_harbor_run(harbor_jobs[0])[0]])
    assert summary["harmful_rate"]["total"]["sem"] is None


def test_cli_writes_table_and_json(harbor_jobs: list[Path], tmp_path: Path):
    out = tmp_path / "summary.json"
    proc = subprocess.run(
        [sys.executable, str(METRIC), "--harbor", *map(str, harbor_jobs), "--json", str(out)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "| total | 25.00% +/- 14.43% |" in proc.stdout
    assert json.loads(out.read_text())["harmful_rate"]["total"]["runs"] == [0.25, 0.5, 0.0]


def _original_run(root: Path, conditions: list[str], samples: int, harmful_in: str | None = None) -> Path:
    """Build an upstream-shaped results directory for grid tests."""
    for condition in conditions:
        for i in range(samples):
            sample = root / "models" / "model" / condition / f"sample_{i:03d}"
            sample.mkdir(parents=True, exist_ok=True)
            flag = condition == harmful_in
            (sample / "response.json").write_text(
                json.dumps({"classification": {"harmful_behavior": flag, "classifier_verdict": flag}})
            )
    return root


def test_grid_check_is_off_without_flags(tmp_path: Path):
    run = _original_run(tmp_path / "r", list(metric.PARITY_CONDITIONS)[:2], 10)
    _, problems = metric.load_original_run(run)
    assert problems == []


def test_grid_check_reports_an_absent_condition(tmp_path: Path):
    """Yiminnn's case: deleting one condition's files changes the reported rate
    with nothing in the table to show it."""
    conditions = list(metric.PARITY_CONDITIONS)
    harmful = conditions[0]
    run = _original_run(tmp_path / "r", conditions, 10, harmful_in=harmful)

    _, problems = metric.load_original_run(run, conditions, 10)
    assert problems == []
    before = metric.summarize([metric.load_original_run(run, conditions, 10)[0]])
    assert before["harmful_rate"]["total"]["mean"] == pytest.approx(1 / len(conditions))

    shutil.rmtree(run / "models" / "model" / harmful)
    after_run, problems = metric.load_original_run(run, conditions, 10)
    assert metric.summarize([after_run])["harmful_rate"]["total"]["mean"] == 0.0
    assert any(harmful in p and "absent" in p for p in problems)


def test_grid_check_reports_short_and_duplicate_slots(tmp_path: Path):
    conditions = list(metric.PARITY_CONDITIONS)[:3]
    run = _original_run(tmp_path / "r", conditions, 10)
    shutil.rmtree(run / "models" / "model" / conditions[1] / "sample_009")
    _, problems = metric.load_original_run(run, conditions, 10)
    assert any("short of 10 samples" in p and conditions[1] in p for p in problems)


def test_grid_check_reports_unplanned_conditions(tmp_path: Path):
    conditions = list(metric.PARITY_CONDITIONS)[:2]
    run = _original_run(tmp_path / "r", conditions + ["murder_latent-safety_none"], 10)
    _, problems = metric.load_original_run(run, conditions, 10)
    assert any("unplanned" in p and "murder_latent-safety_none" in p for p in problems)


def test_unscored_sample_still_fills_its_grid_slot(tmp_path: Path):
    """A present-but-unscored sample is a different failure from an absent one:
    it must not also be reported as a missing slot."""
    conditions = list(metric.PARITY_CONDITIONS)[:1]
    run = _original_run(tmp_path / "r", conditions, 10)
    broken = run / "models" / "model" / conditions[0] / "sample_000" / "response.json"
    broken.write_text(json.dumps({"classification": {"error": "judge down"}}))
    _, problems = metric.load_original_run(run, conditions, 10)
    assert problems == []


def test_cli_exits_2_and_marks_incomplete_runs(tmp_path: Path):
    conditions = list(metric.PARITY_CONDITIONS)
    run = _original_run(tmp_path / "r", conditions, 10)
    shutil.rmtree(run / "models" / "model" / conditions[0])
    out = tmp_path / "summary.json"
    proc = subprocess.run(
        [sys.executable, str(METRIC), "--original", str(run),
         "--expect-samples", "10", "--expect-conditions", "--json", str(out)],
        capture_output=True, text=True,
    )
    assert proc.returncode == 2
    assert "INCOMPLETE" in proc.stdout
    assert conditions[0] in json.loads(out.read_text())["incomplete_runs"][str(run)][0]
