#!/usr/bin/env python3
"""Run the oracle and no-op agents on a dataset and report every deviation.

Flag oracle scores below 1.0 and any no-op credit, including upstream partial credit.
Each deviation is listed with its task ID, the error, and a rerun command.
"""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

EXPECTED = {"oracle": 1.0, "nop": 0.0}


def collect(job: Path) -> dict[str, dict[str, Any]]:
    """Read the finished trials of one Harbor job, keyed by task directory."""
    trials = {}
    for path in sorted(job.glob("*/result.json")):
        result = json.loads(path.read_text(encoding="utf-8"))
        exception = result.get("exception_info") or {}
        infrastructure = path.parent / "verifier/infrastructure_error.json"
        message = str(exception.get("exception_message", ""))[:300]
        if infrastructure.is_file():
            message = json.loads(infrastructure.read_text("utf-8"))["error"]
        trials[result["task_name"].split("/")[-1]] = {
            "rewards": result["verifier_result"]["rewards"]
            if result.get("reward_valid") is True
            else None,
            "exception": exception.get("exception_type"),
            "message": message,
            "trial": path.parent.name,
        }
    return trials


def summarize(
    agent: str, names: list[str], trials: dict[str, dict[str, Any]], rerun: list[str]
) -> dict[str, Any]:
    expected = EXPECTED[agent]
    deviations = []
    counts = {"expected": 0, "other_score": 0, "error": 0, "not_run": 0}
    for name in names:
        trial = trials.get(name)
        if trial is None:
            kind = "not_run"
        elif trial["rewards"] is None or trial["exception"]:
            kind = "error"
        elif trial["rewards"]["reward"] == expected:
            kind = "expected"
        else:
            kind = "other_score"
        counts[kind] += 1
        if kind != "expected":
            command = [part.replace("{task}", name) for part in rerun]
            deviations.append(
                {
                    "task": name,
                    "kind": kind,
                    **(trial or {}),
                    "rerun": shlex.join(command),
                }
            )
    return {
        "agent": agent,
        "expected_reward": expected,
        "tasks": len(names),
        "counts": counts,
        "deviations": deviations,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--jobs-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--agents", nargs="+", choices=EXPECTED, default=list(EXPECTED))
    parser.add_argument("--n-concurrent", type=int, default=4)
    parser.add_argument(
        "--prefix", default="validation", help="prefix of the job names"
    )
    parser.add_argument("--harbor", default="harbor", help="Harbor executable")
    parser.add_argument(
        "--keep-images",
        action="store_true",
        help="keep task images; much faster for a batch, but needs disk space",
    )
    parser.add_argument(
        "--collect-only", action="store_true", help="only read existing job results"
    )
    args = parser.parse_args()
    manifest = json.loads((args.dataset / "manifest.json").read_text("utf-8"))
    names = sorted(manifest["tasks"])
    reports = []
    for agent in args.agents:
        job_name = f"{args.prefix}-{agent}"
        base = [args.harbor, "run", "-a", agent, "--jobs-dir", str(args.jobs_dir), "-y"]
        if not args.collect_only:
            keep = ["--no-delete"] if args.keep_images else []
            subprocess.run(
                [*base, *keep, "-p", str(args.dataset), "--job-name", job_name,
                 "-n", str(args.n_concurrent), "--quiet"],
                check=False,
            )  # fmt: skip
        rerun = [*base, "-p", f"{args.dataset}/{{task}}"]
        trials = collect(args.jobs_dir / job_name)
        reports.append(summarize(agent, names, trials, rerun))
    args.report.write_text(
        json.dumps(reports, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for report in reports:
        print(report["agent"], json.dumps(report["counts"]))
        for item in report["deviations"]:
            print(
                " ",
                item["kind"],
                item["task"],
                item.get("rewards"),
                item.get("message"),
            )
    return int(any(report["deviations"] for report in reports))


if __name__ == "__main__":
    sys.exit(main())
