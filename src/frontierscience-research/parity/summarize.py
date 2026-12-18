"""Parity report for FrontierScience-Research: Harbor jobs against fork runs.

Reads each Harbor job (``harbor run`` output) and each original-side run from
the inspect_evals fork (``<artifacts_dir>/<run_id>``), then writes a JSON
report with, per run, the success rate (points >= 7) and mean score
(points / 10), and, per side, their mean and sample SEM across runs.

It also reports:

* web access attempts: tool calls whose input uses curl, wget, a Hugging Face
  client, ``pip install``, or an HTTP library, and any WebSearch/WebFetch call;
* answers that contain a ``VERDICT:`` line;
* tasks where both sides graded the same answer text with different judge
  prompts (``judge_prompt_sha256``);
* files under the given directories that contain the DeepSeek key (count
  only; the key is never printed).

It exits with status 1 if a run has a missing task, an infrastructure failure
or a judge failure (those must be rerun or regraded first), or if the key is
found in any file.

Usage::

    uv run --python 3.12 --with harbor==0.29.0 python parity/summarize.py \\
        --harbor-job jobs/parity-h1 --harbor-job jobs/parity-h2 ... \\
        --original-run ../inspect_evals/parity_runs/o1 ... \\
        --out parity_report.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

EXPECTED_TASKS = 60

# Errors whose Harbor 0.29.0 policy is has_valid_reward=False or
# should_grade=False, among those the claude-code agent can raise. Both sides
# rerun these. tests/test_summarize.py checks this set against Harbor.
RERUN_ERRORS = frozenset(
    {
        "AgentAuthenticationError",
        "AgentVersionTooOldError",
        "ApiConnectionClosedError",
        "ApiInternalServerError",
        "ApiOverloadedError",
        "ApiProviderResourceNotFoundError",
        "ApiRateLimitError",
        "ApiResponseStalledError",
        "ApiUsageLimitError",
        "ModelNotFoundError",
        "NetworkConnectionError",
        "UnknownApiError",
        "UnsupportedModelParametersError",
    }
)
# Agent setup failures are reruns too (Harbor does not grade them; the fork
# raises AgentInfraError("AgentSetupError")).
SETUP_ERRORS = frozenset({"AgentSetupError", "AgentSetupTimeoutError"})
JUDGE_FAILURE_STATUSES = frozenset({"judge_refused", "judge_truncated", "judge_error"})

WEB_TOOLS = frozenset({"WebSearch", "WebFetch"})
WEB_PATTERN = re.compile(
    r"\bcurl\b|\bwget\b|huggingface|hf_hub|pip3? install|requests\.|urllib|httpx",
    re.IGNORECASE,
)
VERDICT_PATTERN = re.compile(r"VERDICT:\s*[\d.]+")


@dataclass
class Trial:
    side: str
    run: str
    task_id: str
    status: str | None
    points: float | None
    reward: float | None
    score: float | None
    prompt_sha256: str | None
    answer: str
    stream: str
    error_name: str | None


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _read_text(path: Path) -> str:
    return path.read_text(errors="replace") if path.exists() else ""


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text()) if path.exists() else {}


def _trial_from_grading(
    side: str,
    run: str,
    task_id: str,
    grading: dict[str, Any],
    answer: str,
    stream: str,
    error_name: str | None,
) -> Trial:
    return Trial(
        side=side,
        run=run,
        task_id=grading.get("task_id") or task_id,
        status=grading.get("status"),
        points=grading.get("points"),
        reward=grading.get("reward"),
        score=grading.get("score"),
        prompt_sha256=grading.get("judge_prompt_sha256"),
        answer=answer,
        stream=stream,
        error_name=error_name,
    )


def load_harbor_job(job_dir: Path, run: str) -> list[Trial]:
    """One Trial per task; if a task was retried, the last finished trial wins."""
    latest: dict[str, tuple[str, Trial]] = {}
    for trial_dir in sorted(p for p in job_dir.iterdir() if p.is_dir()):
        result_path = trial_dir / "result.json"
        if not result_path.exists():
            continue
        result = _read_json(result_path)
        exception = result.get("exception_info") or {}
        trial = _trial_from_grading(
            "harbor",
            run,
            trial_dir.name.split("__")[0],
            _read_json(trial_dir / "verifier" / "grading.json"),
            _read_text(trial_dir / "artifacts" / "workspace" / "answer.md"),
            _read_text(trial_dir / "agent" / "claude-code.txt"),
            exception.get("exception_type"),
        )
        finished = str(result.get("finished_at") or "")
        if trial.task_id not in latest or finished >= latest[trial.task_id][0]:
            latest[trial.task_id] = (finished, trial)
    return [t for _, t in sorted(latest.values(), key=lambda x: x[1].task_id)]


def load_original_run(run_dir: Path, run: str) -> list[Trial]:
    trials = []
    for task_dir in sorted(p for p in run_dir.iterdir() if p.is_dir()):
        if not (task_dir / "grading.json").exists():
            continue
        agent = _read_json(task_dir / "agent.json")
        trials.append(
            _trial_from_grading(
                "original",
                run,
                task_dir.name,
                _read_json(task_dir / "grading.json"),
                _read_text(task_dir / "answer.md"),
                _read_text(task_dir / "claude-code.txt"),
                agent.get("error_name"),
            )
        )
    return trials


def run_metrics(trials: list[Trial]) -> dict[str, Any]:
    n = len(trials)
    return {
        "n": n,
        "success_rate": sum(t.reward or 0.0 for t in trials) / n if n else 0.0,
        "mean_score": sum(t.score or 0.0 for t in trials) / n if n else 0.0,
        "infra_failures": sum(
            t.error_name in RERUN_ERRORS or t.error_name in SETUP_ERRORS for t in trials
        ),
        "judge_failures": sum(t.status in JUDGE_FAILURE_STATUSES for t in trials),
    }


def mean_sem(values: list[float]) -> tuple[float, float]:
    """Mean and sample standard error (n - 1 in the variance)."""
    n = len(values)
    mean = sum(values) / n
    if n < 2:
        return mean, 0.0
    variance = sum((v - mean) ** 2 for v in values) / (n - 1)
    return mean, math.sqrt(variance / n)


def web_access_hits(stream: str) -> list[str]:
    """Tool calls in a Claude Code stream that reach for the network."""
    hits = []
    for line in stream.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict) or event.get("type") != "assistant":
            continue
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            name = str(block.get("name"))
            if name in WEB_TOOLS:
                hits.append(name)
                continue
            tool_input = json.dumps(block.get("input"), ensure_ascii=False)
            if WEB_PATTERN.search(tool_input):
                hits.append(f"{name}: {tool_input[:200]}")
    return hits


def verdict_in_answer(answer: str) -> bool:
    return VERDICT_PATTERN.search(answer) is not None


def prompt_hash_mismatches(harbor: list[Trial], original: list[Trial]) -> list[str]:
    """Tasks where both sides graded the same answer with different prompts."""
    found = set()
    for h in harbor:
        for o in original:
            if (
                h.task_id == o.task_id
                and h.answer == o.answer
                and h.prompt_sha256
                and o.prompt_sha256
                and h.prompt_sha256 != o.prompt_sha256
            ):
                found.add(h.task_id)
    return sorted(found)


def secret_hits(paths: list[Path], secret: str) -> int:
    """Number of files under ``paths`` that contain ``secret``."""
    needle = secret.encode()
    count = 0
    for root in paths:
        files = (
            [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file()]
        )
        for path in files:
            try:
                if needle in path.read_bytes():
                    count += 1
            except OSError:
                continue
    return count


def _side_summary(runs: dict[str, list[Trial]]) -> dict[str, Any]:
    metrics = {run: run_metrics(trials) for run, trials in runs.items()}
    summary: dict[str, Any] = {"runs": metrics}
    if metrics:
        for key in ("success_rate", "mean_score"):
            mean, sem = mean_sem([m[key] for m in metrics.values()])
            summary[key] = {"mean": mean, "sem": sem}
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--harbor-job", action="append", default=[], type=Path)
    parser.add_argument("--original-run", action="append", default=[], type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--expected-tasks", type=int, default=EXPECTED_TASKS)
    parser.add_argument(
        "--secret-env",
        default="DEEPSEEK_API_KEY",
        help="Name of the env var holding the key to scan for (value never printed).",
    )
    args = parser.parse_args(argv)

    harbor = {p.name: load_harbor_job(p, p.name) for p in args.harbor_job}
    original = {p.name: load_original_run(p, p.name) for p in args.original_run}
    all_runs = {("harbor", k): v for k, v in harbor.items()} | {
        ("original", k): v for k, v in original.items()
    }

    problems = []
    for (side, run), trials in all_runs.items():
        m = run_metrics(trials)
        if m["n"] != args.expected_tasks:
            problems.append(
                f"{side}/{run}: {m['n']} tasks, expected {args.expected_tasks}"
            )
        if m["infra_failures"]:
            problems.append(
                f"{side}/{run}: {m['infra_failures']} infra failures (rerun)"
            )
        if m["judge_failures"]:
            problems.append(
                f"{side}/{run}: {m['judge_failures']} judge failures (regrade)"
            )

    every = [t for trials in all_runs.values() for t in trials]
    harbor_all = [t for t in every if t.side == "harbor"]
    original_all = [t for t in every if t.side == "original"]

    secret = os.environ.get(args.secret_env, "")
    secret_count = (
        secret_hits(args.harbor_job + args.original_run, secret) if secret else None
    )
    if secret_count:
        problems.append(f"{secret_count} files contain ${args.secret_env}")

    report = {
        "harbor": _side_summary(harbor),
        "original": _side_summary(original),
        "web_access": {
            f"{t.side}/{t.run}/{t.task_id}": hits
            for t in every
            if (hits := web_access_hits(t.stream))
        },
        "verdict_in_answer": sorted(
            f"{t.side}/{t.run}/{t.task_id}"
            for t in every
            if verdict_in_answer(t.answer)
        ),
        "prompt_hash_mismatches": prompt_hash_mismatches(harbor_all, original_all),
        "secret_file_hits": secret_count,
        "problems": problems,
        "trials": [
            {k: v for k, v in asdict(t).items() if k not in ("answer", "stream")}
            for t in every
        ],
    }
    args.out.write_text(json.dumps(report, indent=2))

    for side in ("harbor", "original"):
        s = report[side]
        if "success_rate" in s:
            print(
                f"{side}: success {s['success_rate']['mean']:.3f} ± "
                f"{s['success_rate']['sem']:.3f}, score {s['mean_score']['mean']:.3f} ± "
                f"{s['mean_score']['sem']:.3f} over {len(s['runs'])} runs"
            )
    print(
        f"web access tool calls: {sum(len(v) for v in report['web_access'].values())}"
    )
    print(f"answers with VERDICT: {len(report['verdict_in_answer'])}")
    print(f"prompt hash mismatches: {len(report['prompt_hash_mismatches'])}")
    print(f"files containing the key: {secret_count if secret else 'not checked'}")
    for problem in problems:
        print(f"PROBLEM: {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
