#!/usr/bin/env python3
"""Summarize parity runs of the original benchmark and of Harbor.

Each run is one of these:

* a Harbor job directory;
* a file that the upstream ``acc_evaluation.py`` wrote to ``processed_outputs``;
* a JSON file that maps Harbor task IDs to a score or to an object of scores::

    {"task-a": 1.0, "task-b": {"reward": 0.5}}

Both sides must cover exactly the same tasks in every run. A trial without a
valid score is an error to resolve, not a zero, so the script stops and names it.
This includes a score that Harbor marks as invalid.

Upstream sends an empty response to its judge, which often accepts it. The Harbor
verifier scores it 0. The script therefore refuses upstream output with empty
responses, unless ``--empty-as-zero`` applies the Harbor rule to both sides.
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


class ParityError(ValueError):
    """The runs cannot be compared."""


def load_upstream(
    path: Path, rows: list[dict[str, Any]], empty_as_zero: bool
) -> dict[str, float]:
    """Read upstream verdicts under the task IDs and the empty-response rule."""
    scores = {}
    unresolved = []
    failed = []
    empty = accepted = 0
    for row in rows:
        name = row["id"].replace("_", "-")
        if name in scores:
            raise ParityError(f"{path}: duplicate task {name}")
        correct = row.get("correct")
        response = row.get("response")
        is_empty = not isinstance(response, str) or not response.strip()
        if (
            not isinstance(response, str)
            or row.get("generation_failed", None if is_empty else False) is not False
        ):
            failed.append(name)
            scores[name] = 0.0  # reserve the ID for duplicate detection only
            continue
        if is_empty:
            empty += 1
            accepted += int(correct is True)
            # With --empty-as-zero the judge verdict cannot affect this score.
            scores[name] = 0.0
            continue
        # Older files cannot distinguish a failed call from a genuine miss.
        ambiguous = not correct and not row.get("extracted_answer")
        if (
            not isinstance(correct, bool)
            or row.get("judge_failed", ambiguous) is not False
        ):
            unresolved.append(name)
        scores[name] = float(correct is True)
    if failed:
        raise ParityError(
            f"{path}: failed or unverified generations, rerun IDs {failed}"
        )
    if unresolved:
        raise ParityError(
            f"{path}: {len(unresolved)} unresolved judge verdicts for {unresolved[:10]}. "
            "Re-evaluate with evaluate_upstream.py in a fresh evaluation directory"
        )
    if empty and not empty_as_zero:
        raise ParityError(
            f"{path}: {empty} empty responses, {accepted} of them judged correct; "
            "Harbor scores an empty response 0. Agree on one rule for both sides, "
            "then pass --empty-as-zero to apply the Harbor rule"
        )
    return scores


def load_run(
    path: Path, metric: str, *, empty_as_zero: bool = False
) -> dict[str, float]:
    scores: dict[str, Any]
    if path.is_dir():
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
        content = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(content, list):
            content = load_upstream(path, content, empty_as_zero)
        scores = content
    run, missing = {}, []
    for name, value in scores.items():
        if isinstance(value, dict) and value.get("judge_is_mock"):
            raise ParityError(f"{path}: {name} was scored by the mock judge")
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
    parser.add_argument(
        "--empty-as-zero",
        action="store_true",
        help="score empty upstream responses 0, as the Harbor verifier does",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        report = summarize(
            [
                load_run(path, args.metric, empty_as_zero=args.empty_as_zero)
                for path in args.original
            ],
            [
                load_run(path, args.metric, empty_as_zero=args.empty_as_zero)
                for path in args.harbor
            ],
            args.metric,
        )
    except ParityError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    report["empty_as_zero"] = args.empty_as_zero
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
