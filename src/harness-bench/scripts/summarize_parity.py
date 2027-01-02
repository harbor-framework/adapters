#!/usr/bin/env python3
"""Summarize parity runs of the original benchmark and of Harbor.

Each run is one of these:

* a Harbor job directory;
* a directory with the upstream run roots of one run, named after their suites:
  ``general/summary.json`` and ``multimodal/summary.json``;
* a JSON file that maps Harbor task IDs to a score or to an object of scores::

    {"task-a": 1.0, "task-b": {"reward": 0.5, "task_success": 0}}

Both sides must cover exactly the same tasks in every run. A trial without a
valid score is an error to resolve, not a zero, so the script stops and names it.
This includes a score that Harbor marks as invalid, and a score of an upstream
task that ended with an infrastructure error or has not ended.
The report has the mean and the sample standard error of the run means, and
whether the two ranges of run means overlap. It never invents a missing run.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

# ``SCOREABLE_STATUSES`` of the upstream ``tools/run_benchmark.py``.
SCOREABLE = {"completed", "protocol_error", "model_error", "timeout"}


class ParityError(ValueError):
    """The runs cannot be compared."""


def load_upstream(summaries: list[Path]) -> dict[str, Any]:
    """Read upstream summaries under the task IDs and metric names of Harbor.

    A task can have a number although its trial failed. As upstream, count only the
    numbers of scoreable trials.
    """
    scores = {}
    for path in summaries:
        has_records = (path.parent / "tasks").is_dir()
        for row in json.loads(path.read_text(encoding="utf-8"))["tasks"]:
            if row["status"] == "not_selected":
                continue
            name = f"{path.parent.name}-{row['task_id']}"
            if name in scores:
                raise ParityError(f"{path}: duplicate task {name}")
            if row["status"] not in SCOREABLE:
                scores[name] = None
                continue
            # Upstream keeps the deterministic score on judge errors. The
            # judge status lives in the task record, not in summary.json.
            if has_records or row.get("result_path"):
                check_judge(path.parent, row["task_id"])
            success = row["task_success"]
            scores[name] = {
                "reward": row["outcome_score"],
                "task_success": None if success is None else float(success),
            }
    return scores


def check_judge(suite: Path, task_id: str) -> None:
    # Runs may have moved since the runner wrote its absolute result_path.
    tasks = (suite / "tasks").resolve()
    record = (tasks / task_id / "result.json").resolve()
    if not record.is_relative_to(tasks) or not record.is_file():
        raise ParityError(f"{suite}: missing task record for {task_id}")
    result = json.loads(record.read_text(encoding="utf-8"))
    if result.get("task_id") != task_id:
        raise ParityError(f"{record}: expected task {task_id}")
    judge = result.get("semantic_judge") or {}
    if judge.get("status") == "error":
        raise ParityError(f"{record}: unresolved semantic judge")


def load_run(path: Path, metric: str) -> dict[str, float]:
    if summaries := sorted(path.glob("*/summary.json")):
        scores = load_upstream(summaries)
    elif path.is_dir():
        scores = {}
        for result_path in sorted(path.glob("*/result.json")):
            result = json.loads(result_path.read_text(encoding="utf-8"))
            name = result["task_name"].split("/")[-1]
            if name in scores:
                raise ParityError(
                    f"{path}: {name} has several trials; pass one per run"
                )
            # Harbor keeps the rewards of a trial that a later error made invalid.
            valid = result.get("reward_valid") is True
            scores[name] = result["verifier_result"]["rewards"] if valid else None
    else:
        scores = json.loads(path.read_text(encoding="utf-8"))
    run, missing = {}, []
    for name, value in scores.items():
        if isinstance(value, dict) and value.get("semantic_judge_unresolved"):
            raise ParityError(f"{path}: {name} has an unresolved semantic judge")
        score = value.get(metric) if isinstance(value, dict) else value
        if isinstance(score, bool) or not isinstance(score, int | float):
            missing.append(name)
        else:
            run[name] = float(score)
    if missing:
        raise ParityError(
            f"{path}: no valid {metric!r} score for {sorted(missing)[:10]}"
        )
    if not run:
        raise ParityError(f"{path}: no trials")
    return run


def summarize_side(runs: list[dict[str, float]]) -> dict[str, Any]:
    # Six decimals drop floating-point noise, but keep a difference in one task.
    means = [round(100 * statistics.fmean(run.values()), 6) for run in runs]
    sem = statistics.stdev(means) / len(means) ** 0.5
    return {
        "runs": means,
        "mean": statistics.fmean(means),
        "sem": sem,
        "summary": f"{statistics.fmean(means):.2f} ± {sem:.2f}",
    }


def summarize(
    original: list[dict[str, float]], harbor: list[dict[str, float]], metric: str
) -> dict[str, Any]:
    if len(original) < 2 or len(harbor) < 2:
        raise ParityError("parity needs at least two runs on each side")
    tasks = set(original[0])
    for run in [*original, *harbor]:
        if set(run) != tasks:
            difference = sorted(set(run) ^ tasks)
            raise ParityError(f"runs cover different tasks: {difference[:10]}")
    report = summarize_tasks(original, harbor, metric)
    suites = {}
    for suite in ("general", "multimodal"):
        prefix = suite + "-"
        if any(name.startswith(prefix) for name in tasks):
            suites[suite] = summarize_tasks(
                select_suite(original, prefix), select_suite(harbor, prefix), metric
            )
    report["suites"] = suites
    return report


def select_suite(runs: list[dict[str, float]], prefix: str) -> list[dict[str, float]]:
    return [
        {name: score for name, score in run.items() if name.startswith(prefix)}
        for run in runs
    ]


def summarize_tasks(
    original: list[dict[str, float]], harbor: list[dict[str, float]], metric: str
) -> dict[str, Any]:
    tasks = original[0].keys()
    left, right = summarize_side(original), summarize_side(harbor)
    overlap = max(left["runs"]) >= min(right["runs"]) and max(right["runs"]) >= min(
        left["runs"]
    )
    gaps = {
        name: statistics.fmean(run[name] for run in harbor)
        - statistics.fmean(run[name] for run in original)
        for name in tasks
    }
    largest = sorted(gaps.items(), key=lambda item: (-abs(item[1]), item[0]))
    return {
        "metric": metric,
        "tasks": len(tasks),
        "original": left,
        "harbor": right,
        "ranges_overlap": overlap,
        "largest_task_gaps": {name: gap for name, gap in largest[:20] if gap},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--original", nargs="+", type=Path, required=True)
    parser.add_argument("--harbor", nargs="+", type=Path, required=True)
    parser.add_argument("--metric", default="reward")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        report = summarize(
            [load_run(path, args.metric) for path in args.original],
            [load_run(path, args.metric) for path in args.harbor],
            args.metric,
        )
    except ParityError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
