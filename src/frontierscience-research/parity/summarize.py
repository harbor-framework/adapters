"""Parity report for FrontierScience-Research: Harbor jobs against fork runs.

Reads each Harbor job (``harbor run`` output) and each original-side run from
the inspect_evals fork (``<artifacts_dir>/<run_id>``), then writes a JSON
report with, per run, the success rate (points >= 7), the mean score
(points / 10) and the counts of scored, rerun and regraded trials, and, per
side, the mean and sample SEM of both metrics across runs.

It also checks:

* that every trial has a valid reward: on the Harbor side Harbor's own
  ``reward_valid`` and a scored ``grading.json``; on the fork side a scored
  ``grading.json`` and ``agent.json``;
* that every trial's judge prompt hash equals the hash of the grader's
  template filled with that side's problem, rubric and saved answer, and that
  both sides hold the same problem and rubric for each task;
* that no final trial's Claude Code stream shows an error Harbor would rerun
  (Harbor's own error patterns, run over the stream);
* web access attempts: tool calls whose input uses curl, wget, a Hugging Face
  client, ``pip install`` or an HTTP library, and any WebSearch/WebFetch call;
* answers that contain a ``VERDICT:`` line;
* files that contain the DeepSeek key, including members of ``.eval`` logs
  (count only; the key is never printed).

It exits with status 1 if a run has a missing or invalid trial, a prompt hash
or task text mismatch, a stream that shows a rerun error, a file containing
the key, or a file it could not scan.

Usage (from the adapters repository root)::

    uv run --python 3.12 --with harbor==0.29.0 --with zstandard python \\
        src/frontierscience-research/parity/summarize.py \\
        --harbor-job jobs/parity-h1 --harbor-job jobs/parity-h2 ... \\
        --original-run <fork artifacts>/o1 ... \\
        --scan-dir <fork artifacts>/logs \\
        --out parity_report.json
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import os
import re
import struct
import sys
import zipfile
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

EXPECTED_TASKS = 60
ADAPTER_DIR = Path(__file__).resolve().parents[1]
GRADER_PATH = (
    ADAPTER_DIR
    / "src"
    / "frontierscience_research"
    / "task-template"
    / "tests"
    / "grader.py"
)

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
# raises AgentInfraError("AgentSetupError") or ("AgentSetupTimeoutError")).
SETUP_ERRORS = frozenset({"AgentSetupError", "AgentSetupTimeoutError"})
JUDGE_FAILURE_STATUSES = frozenset({"judge_refused", "judge_truncated", "judge_error"})
SCORED_STATUSES = frozenset({"graded", "unparsed_verdict", "no_answer"})

WEB_TOOLS = frozenset({"WebSearch", "WebFetch"})
WEB_PATTERN = re.compile(
    r"\bcurl\b|\bwget\b|huggingface|hf_hub|pip3? install|requests\.|urllib|httpx",
    re.IGNORECASE,
)
VERDICT_PATTERN = re.compile(r"VERDICT:\s*[\d.]+", re.IGNORECASE)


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
    valid: bool = True
    reruns: int = 0
    regraded: bool = False
    served_models: list[str] = field(default_factory=list)
    problem: str | None = None
    rubric: str | None = None


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _read_text(path: Path) -> str:
    # Same call as the grader: universal newlines, undecodable bytes replaced.
    return path.read_text(errors="replace") if path.is_file() else ""


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text()) if path.exists() else {}


def _events(stream: str) -> list[dict[str, Any]]:
    events = []
    for raw_line in stream.splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def served_models(stream: str) -> list[str]:
    """Distinct ``message.model`` values of assistant events, first seen first."""
    models: list[str] = []
    for event in _events(stream):
        message = event.get("message")
        model = message.get("model") if isinstance(message, dict) else None
        if (
            event.get("type") == "assistant"
            and isinstance(model, str)
            and model not in models
        ):
            models.append(model)
    return models


def load_grader_template() -> str:
    """``RESEARCH_GRADING_TEMPLATE`` from grader.py, read without importing it."""
    tree = ast.parse(GRADER_PATH.read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "RESEARCH_GRADING_TEMPLATE"
            for t in node.targets
        ):
            value = node.value
            # The grader writes it as """...""".strip().
            if (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Attribute)
                and value.func.attr == "strip"
                and not value.args
            ):
                return str(ast.literal_eval(value.func.value)).strip()
            return str(ast.literal_eval(value))
    raise ValueError(f"RESEARCH_GRADING_TEMPLATE not found in {GRADER_PATH}")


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
        served_models=served_models(stream),
    )


def load_harbor_job(
    job_dir: Path, run: str, tasks_dir: Path | None = None
) -> list[Trial]:
    """One Trial per task, from the last finished trial dir of that task.

    Earlier non-regrade trial dirs of the same task count as reruns. A trial is
    valid when Harbor marked its reward valid and its grading was scored.
    """
    by_task: dict[str, list[tuple[str, bool, Path, dict[str, Any]]]] = {}
    for trial_dir in sorted(p for p in job_dir.iterdir() if p.is_dir()):
        result_path = trial_dir / "result.json"
        if not result_path.exists():
            continue
        result = _read_json(result_path)
        source = (_read_json(trial_dir / "config.json").get("source_trial")) or {}
        is_regrade = source.get("action") == "regrade"
        task_id = trial_dir.name.split("__")[0]
        finished = str(result.get("finished_at") or "")
        by_task.setdefault(task_id, []).append(
            (finished, is_regrade, trial_dir, result)
        )

    trials = []
    for task_id, entries in sorted(by_task.items()):
        entries.sort(key=lambda e: e[0])
        _, is_regrade, trial_dir, result = entries[-1]
        exception = result.get("exception_info") or {}
        grading = _read_json(trial_dir / "verifier" / "grading.json")
        trial = _trial_from_grading(
            "harbor",
            run,
            task_id,
            grading,
            _read_text(trial_dir / "artifacts" / "workspace" / "answer.md"),
            _read_text(trial_dir / "agent" / "claude-code.txt"),
            exception.get("exception_type"),
        )
        trial.valid = (
            result.get("reward_valid") is True
            and grading.get("status") in SCORED_STATUSES
        )
        trial.reruns = sum(not regrade for _, regrade, _, _ in entries) - 1
        trial.regraded = is_regrade
        if tasks_dir is not None:
            task = _read_json(tasks_dir / task_id / "tests" / "task.json")
            trial.problem, trial.rubric = task.get("problem"), task.get("rubric")
        trials.append(trial)
    return trials


def load_original_run(run_dir: Path, run: str) -> list[Trial]:
    """One Trial per task directory that has a grading.json."""
    trials = []
    for task_dir in sorted(p for p in run_dir.iterdir() if p.is_dir()):
        if not (task_dir / "grading.json").exists():
            continue
        grading = _read_json(task_dir / "grading.json")
        agent = _read_json(task_dir / "agent.json")
        trial = _trial_from_grading(
            "original",
            run,
            task_dir.name,
            grading,
            _read_text(task_dir / "answer.md"),
            _read_text(task_dir / "claude-code.txt"),
            agent.get("error_name"),
        )
        trial.valid = bool(agent) and grading.get("status") in SCORED_STATUSES
        infra_log = run_dir / "_infra" / f"{trial.task_id}.jsonl"
        trial.reruns = len(_read_text(infra_log).splitlines())
        trial.regraded = "regraded_from" in grading
        if agent.get("served_models"):
            trial.served_models = list(agent["served_models"])
        task = _read_json(task_dir / "task.json")
        trial.problem, trial.rubric = task.get("problem"), task.get("rubric")
        trials.append(trial)
    return trials


def run_metrics(trials: list[Trial]) -> dict[str, Any]:
    n = len(trials)
    return {
        "n": n,
        "success_rate": sum(t.reward or 0.0 for t in trials) / n if n else 0.0,
        "mean_score": sum(t.score or 0.0 for t in trials) / n if n else 0.0,
        "scored": sum(t.valid for t in trials),
        "invalid_trials": sum(not t.valid for t in trials),
        "reruns": sum(t.reruns for t in trials),
        "regraded": sum(t.regraded for t in trials),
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
    for event in _events(stream):
        if event.get("type") != "assistant":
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


def stream_rerun_error(stream: str) -> str | None:
    """The rerun error Harbor's patterns find in a stream that did not succeed.

    Uses Harbor's own ``ERROR_PATTERNS`` and stream filter, so it needs Harbor
    installed. Returns None for a stream whose last result event succeeded.
    """
    from harbor.agents.installed.base import BaseInstalledAgent, filter_jsonl_events

    results = [e for e in _events(stream) if e.get("type") == "result"]
    if results and results[-1].get("is_error") is False:
        return None

    def is_harness_error(event: dict[str, Any]) -> bool:
        if event.get("type") == "error":
            return True
        return event.get("type") == "result" and (
            event.get("is_error") is True
            or str(event.get("subtype", "")).startswith("error")
        )

    output = filter_jsonl_events(stream, is_harness_error)
    best: tuple[int, str] | None = None
    for pattern in BaseInstalledAgent.ERROR_PATTERNS:
        for match in re.finditer(pattern.pattern, output, re.IGNORECASE):
            if best is None or match.end() > best[0]:
                best = (match.end(), pattern.exception.__name__)
    if best is not None and best[1] in RERUN_ERRORS:
        return best[1]
    return None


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


def prompt_hash_problems(trials: list[Trial], template: str) -> list[str]:
    """Trials whose recorded prompt hash is not the template filled with their inputs."""
    bad = []
    for t in trials:
        if not t.prompt_sha256 or t.problem is None or t.rubric is None:
            continue
        expected = sha256_text(
            template.format(problem=t.problem, rubric=t.rubric, answer=t.answer)
        )
        if expected != t.prompt_sha256:
            bad.append(f"{t.side}/{t.run}/{t.task_id}")
    return bad


def task_text_mismatches(harbor: list[Trial], original: list[Trial]) -> list[str]:
    """Tasks whose problem or rubric differs between the two sides."""
    texts: dict[str, set[tuple[str, str]]] = {}
    for t in harbor + original:
        if t.problem is not None and t.rubric is not None:
            texts.setdefault(t.task_id, set()).add((t.problem, t.rubric))
    return sorted(task for task, seen in texts.items() if len(seen) > 1)


def _zip_members(path: Path) -> list[bytes]:
    """Decompressed members of a zip file (``.eval`` logs use zstd, method 93)."""
    members = []
    with zipfile.ZipFile(path) as archive, path.open("rb") as raw:
        for info in archive.infolist():
            if info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                members.append(archive.read(info))
                continue
            if info.compress_type != 93:
                raise ValueError(f"unsupported zip compression {info.compress_type}")
            import zstandard

            raw.seek(info.header_offset)
            header = raw.read(30)
            name_len, extra_len = struct.unpack("<HH", header[26:30])
            raw.seek(info.header_offset + 30 + name_len + extra_len)
            data = raw.read(info.compress_size)
            members.append(
                zstandard.ZstdDecompressor().decompressobj().decompress(data)
            )
    return members


def secret_hits(
    paths: list[Path], secret: str, unscannable: list[str] | None = None
) -> int:
    """Number of files (or ``.eval`` members) under ``paths`` that contain ``secret``.

    Files that cannot be read, or ``.eval`` members that cannot be decompressed,
    are appended to ``unscannable``.
    """
    needle = secret.encode()
    count = 0
    for root in paths:
        files = (
            [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file()]
        )
        for path in files:
            try:
                if path.suffix == ".eval" and zipfile.is_zipfile(path):
                    count += sum(needle in member for member in _zip_members(path))
                elif needle in path.read_bytes():
                    count += 1
            except (
                OSError,
                ValueError,
                ImportError,
                zlib.error,
                zipfile.BadZipFile,
            ) as exc:
                if unscannable is not None:
                    unscannable.append(f"{path}: {type(exc).__name__}")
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
    parser.add_argument(
        "--harbor-tasks",
        type=Path,
        default=Path("datasets/frontierscience-research"),
        help="Generated task dirs (for each task's tests/task.json).",
    )
    parser.add_argument(
        "--scan-dir",
        action="append",
        default=[],
        type=Path,
        help="Extra directory to scan for the key, such as the fork's Inspect log dir.",
    )
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--expected-tasks", type=int, default=EXPECTED_TASKS)
    parser.add_argument(
        "--secret-env",
        default="DEEPSEEK_API_KEY",
        help="Name of the env var holding the key to scan for (value never printed).",
    )
    args = parser.parse_args(argv)

    tasks_dir = args.harbor_tasks if args.harbor_tasks.is_dir() else None
    harbor = {p.name: load_harbor_job(p, p.name, tasks_dir) for p in args.harbor_job}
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
        if m["invalid_trials"]:
            problems.append(
                f"{side}/{run}: {m['invalid_trials']} invalid trials "
                f"({m['infra_failures']} infra, {m['judge_failures']} judge); "
                "rerun or regrade them"
            )

    every = [t for trials in all_runs.values() for t in trials]
    harbor_all = [t for t in every if t.side == "harbor"]
    original_all = [t for t in every if t.side == "original"]

    hash_problems = prompt_hash_problems(every, load_grader_template())
    text_mismatches = task_text_mismatches(harbor_all, original_all)
    if harbor_all and tasks_dir is None:
        problems.append(
            f"no task dir at {args.harbor_tasks}; Harbor prompt hashes unchecked"
        )
    if hash_problems:
        problems.append(
            f"{len(hash_problems)} trials with an unexpected judge prompt hash"
        )
    if text_mismatches:
        problems.append(
            f"{len(text_mismatches)} tasks with different problem or rubric"
        )

    try:
        stream_errors = {
            f"{t.side}/{t.run}/{t.task_id}": name
            for t in every
            if t.valid and (name := stream_rerun_error(t.stream))
        }
    except ImportError:
        stream_errors = {}
        problems.append("Harbor is not installed; stream classifier not run")
    if stream_errors:
        problems.append(
            f"{len(stream_errors)} scored trials whose stream shows a rerun error"
        )

    secret = os.environ.get(args.secret_env, "")
    unscannable: list[str] = []
    scan_paths = args.harbor_job + args.original_run + args.scan_dir
    secret_count = secret_hits(scan_paths, secret, unscannable) if secret else None
    if secret_count:
        problems.append(f"{secret_count} files contain ${args.secret_env}")
    if unscannable:
        problems.append(f"{len(unscannable)} files could not be scanned for the key")

    report = {
        "harbor": _side_summary(harbor),
        "original": _side_summary(original),
        "served_models": sorted({m for t in every for m in t.served_models}),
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
        "prompt_hash_problems": hash_problems,
        "task_text_mismatches": text_mismatches,
        "stream_rerun_errors": stream_errors,
        "secret_file_hits": secret_count,
        "unscannable_files": unscannable,
        "problems": problems,
        "trials": [
            {
                k: v
                for k, v in asdict(t).items()
                if k not in ("answer", "stream", "problem", "rubric")
            }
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
    print(f"served models: {', '.join(report['served_models']) or 'none'}")
    print(
        f"web access tool calls: {sum(len(v) for v in report['web_access'].values())}"
    )
    print(f"answers with VERDICT: {len(report['verdict_in_answer'])}")
    print(f"prompt hash problems: {len(hash_problems)}")
    print(f"files containing the key: {secret_count if secret else 'not checked'}")
    for problem in problems:
        print(f"PROBLEM: {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
