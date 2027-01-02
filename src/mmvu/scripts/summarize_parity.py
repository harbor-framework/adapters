#!/usr/bin/env python3
"""Summarize parity runs of the original benchmark and of Harbor.

The CLI requires the generated dataset, upstream wrapper rows and recorded
Harbor jobs. Low-level readers can inspect historical files offline, but the
CLI never reports parity for scores without comparable judge provenance.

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
import math
import statistics
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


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
    known_judges = {row.get("judge_model") for row in rows}
    if len(known_judges) > 1:
        raise ParityError(f"{path}: mixed judge models")
    for row in rows:
        name = row["id"].replace("_", "-")
        if name in scores:
            raise ParityError(f"{path}: duplicate task {name}")
        correct = row.get("correct")
        response = row.get("response")
        is_empty = not isinstance(response, str) or not response.strip()
        if (
            not isinstance(response, str)
            or (
                is_empty
                and row.get("finish_reason") != "stop"
                and not (
                    row.get("terminal_as_zero") is True
                    and row.get("generation_error") in {"refused", "empty_length"}
                )
            )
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
            "Inspect the saved answers and retry transient failures with --resume"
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
            if not math.isfinite(score) or not 0 <= score <= 1:
                raise ParityError(f"{path}: invalid score for {name}")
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


def comparable_runs(
    dataset: Path, original: list[Path], harbor: list[Path], empty_as_zero: bool
) -> dict:
    manifest = json.loads((dataset / "manifest.json").read_text())
    options = manifest["identity"]["options"]
    if (
        options["judge"] != "openai"
        or options["frames"] != 32
        or options["prompt"] != "cot"
    ):
        raise ParityError("expected real judge and 32-frame CoT tasks")
    model = options["judge_model"]
    url = urlsplit(options["judge_base_url"])
    endpoint = f"{url.scheme}://{url.netloc.lower()}{url.path.rstrip('/')}"

    def check(row, name):
        if (
            row.get("terminal_as_zero") is not options["terminal_as_zero"]
            or row.get("frames") != 32
            or row.get("prompt") != "cot"
        ):
            raise ParityError(
                f"{name}: incompatible scoring policy, frame count or prompt"
            )
        if (row.get("judge_model"), row.get("judge_endpoint")) != (model, endpoint):
            raise ParityError(f"{name}: missing or mismatched judge model or endpoint")

    if len(original) != len(harbor) or len({p.resolve() for p in harbor}) != len(
        harbor
    ):
        raise ParityError("provide distinct paired runs")
    rounds = set()
    agents = set()
    left, right = [], []
    for path, job in zip(original, harbor, strict=True):
        rows = json.loads(path.read_text())
        if not isinstance(rows, list) or not rows or not job.is_dir():
            raise ParityError(
                "expected upstream wrapper results and Harbor job directories"
            )
        run = rows[0].get("round")
        if not run or run in rounds:
            raise ParityError("missing or duplicate round")
        rounds.add(run)
        for row in rows:
            check(row, row["id"])
            if (
                row.get("round") != run
                or row.get("generation_failed") is not False
                or (
                    row.get("finish_reason") not in ("stop", "length")
                    and not (
                        options["terminal_as_zero"]
                        and row.get("generation_error") == "refused"
                    )
                )
                or not row.get("agent_model")
            ):
                raise ParityError(
                    f"{path}: invalid generation metadata for {row['id']}"
                )
            agents.add(row["agent_model"])
        scores = load_upstream(path, rows, empty_as_zero)
        if set(scores) != set(manifest["tasks"]):
            raise ParityError(f"{path}: incomplete or unexpected task set")
        left.append(scores)
        rewards = load_run(job, "reward")
        for result in job.glob("*/result.json"):
            trial = json.loads(result.read_text())
            name = trial["task_name"].split("/")[-1]
            detail = json.loads(
                (result.parent / "verifier/judge_result.json").read_text()
            )
            check(detail, name)
            if detail["id"].replace("_", "-") != name or detail.get("judge") not in (
                None,
                model,
            ):
                raise ParityError(f"{name}: mismatched trial or judge")
            if detail["status"] == "empty_submission":
                evidence = result.parent / "agent/mmvu_generation.json"
                if not empty_as_zero or not evidence.is_file():
                    raise ParityError(
                        f"{name}: blank requires --empty-as-zero and generation evidence"
                    )
                event = json.loads(evidence.read_text())
                stopped = (
                    event.get("finish_reason") == "stop"
                    and event.get("generation_error") is None
                )
                terminal = options["terminal_as_zero"] and event.get(
                    "generation_error"
                ) in {"refused", "empty_length"}
                if (
                    event.get("id") != detail["id"]
                    or event.get("generation_failed") is not False
                    or not (stopped or terminal)
                ):
                    raise ParityError(f"{name}: unverified blank")
            allowed = {"correct", "incorrect", "empty_submission", "invalid_submission"}
            if options["terminal_as_zero"]:
                allowed.update({"refused", "truncated"})
            if detail.get("status") not in allowed or rewards[name] != float(
                detail["status"] == "correct"
            ):
                raise ParityError(f"{name}: inconsistent or invalid verifier outcome")
            configured = trial["config"]["agent"]["model_name"]
            if not configured or configured not in {
                rows[0]["agent_model"],
                "openai/" + rows[0]["agent_model"],
            }:
                raise ParityError(f"{name}: agent model mismatch")
        right.append(rewards)
    if len(agents) != 1:
        raise ParityError("mixed video models")
    return summarize(left, right, "reward") | {
        "judge_model": model,
        "judge_endpoint": endpoint,
        "agent_model": agents.pop(),
        "terminal_as_zero": options["terminal_as_zero"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--original", nargs="+", type=Path, required=True)
    parser.add_argument("--harbor", nargs="+", type=Path, required=True)
    parser.add_argument("--metric", choices=["reward"], default="reward")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument(
        "--empty-as-zero",
        action="store_true",
        help="score empty upstream responses 0, as the Harbor verifier does",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        report = comparable_runs(
            args.dataset, args.original, args.harbor, args.empty_as_zero
        )
    except (ValueError, OSError, KeyError, TypeError) as exc:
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
