"""Replay saved Harbor submissions with the real ITBench-AA task verifier."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from summarize import read_task_manifest

VERIFIER_DIR = (
    Path(__file__).resolve().parents[1] / "src/itbench_aa/task-template/tests"
)
ANSWER = "artifacts/workspace/answer.json"
MANIFEST = "artifacts/manifest.json"
# The separate verifier receives the published logs, not the host agent log mount.
PUBLISHED_LOGS = "artifacts/logs/artifacts/agent"
INPUT_DIAGNOSTICS = (
    "answer_format_valid",
    "answer_recovered_from_transcript",
    "turn_count",
)

_RUN_VERIFIER = """
import sys
from pathlib import Path

import grade

root = Path(sys.argv[1])
grade.GROUND_TRUTH_PATH = root / 'ground_truth.yaml'
grade.ANSWER_PATH = root / 'answer.json'
grade.TRANSCRIPT_DIRS = (root / 'agent',)
grade.REWARD_DIR = root / 'verifier'
grade.REWARD_PATH = grade.REWARD_DIR / 'reward.json'
raise SystemExit(grade.main())
"""


def _sha(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _replay_trial(
    trial: Path,
    saved: dict[str, Any],
    key: Path,
    verifier_dir: Path,
    non_submission: bool,
) -> dict[str, Any]:
    agent = saved["agent_info"]["name"]
    if agent not in {"oracle", "stirrup"}:
        raise ValueError(f"unsupported replay agent {agent!r}: {trial}")
    raw_rewards = saved["verifier_result"]["rewards"]
    if saved.get("exception_info") or raw_rewards != _read_json(
        trial / "verifier/reward.json"
    ):
        raise ValueError(f"missing or inconsistent recorded verifier output: {trial}")

    answer = trial / ANSWER
    has_answer = answer.is_file()
    if has_answer == non_submission:
        raise ValueError(
            f"saved answer does not match declared submission status: {trial}"
        )
    if agent == "stirrup":
        manifest = _read_json(trial / MANIFEST)
        entries = [
            entry for entry in manifest if entry["source"] == "/workspace/answer.json"
        ]
        expected = "failed" if non_submission else "ok"
        if len(entries) != 1 or entries[0]["status"] != expected:
            raise ValueError(
                f"answer artifact status does not match the saved input: {trial}"
            )
        if non_submission and (
            raw_rewards["reward"] != 0 or raw_rewards["answer_format_valid"] != 0
        ):
            raise ValueError(f"recorded reward contradicts a non-submission: {trial}")
    elif non_submission:
        raise ValueError(f"oracle trial needs a saved submission: {trial}")

    logs = trial / PUBLISHED_LOGS
    if agent == "stirrup" and not (logs / "trajectory.json").is_file():
        raise ValueError(f"missing published verifier trajectory: {trial}")
    with tempfile.TemporaryDirectory(prefix="itbench-aa-verifier-") as temp:
        work = Path(temp)
        shutil.copyfile(key, work / "ground_truth.yaml")
        if has_answer:
            shutil.copyfile(answer, work / "answer.json")
        if logs.is_dir():
            shutil.copytree(logs, work / "agent")
        completed = subprocess.run(
            [sys.executable, "-B", "-c", _RUN_VERIFIER, str(work)],
            cwd=verifier_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        reward_path = work / "verifier/reward.json"
        if completed.returncode or not reward_path.is_file():
            raise ValueError(f"verifier failed for {trial}: {completed.stderr.strip()}")
        rewards = _read_json(reward_path)
        reward = rewards.get("reward")
        if (
            type(reward) not in (int, float)
            or not math.isfinite(reward)
            or not 0 <= reward <= 1
        ):
            raise ValueError(f"invalid replay reward: {trial}")
        for field in INPUT_DIAGNOSTICS:
            if rewards[field] != raw_rewards[field]:
                raise ValueError(
                    f"replay input disagrees with recorded {field}: {trial}"
                )
        inputs = {
            p.relative_to(work).as_posix(): _sha(p)
            for p in sorted(work.rglob("*"))
            if p.is_file() and p != reward_path
        }
    return {
        "trial_name": saved["trial_name"],
        "task_name": saved["task_name"],
        "agent_info": {"name": agent},
        "verifier_result": {"rewards": rewards},
        "offline_replay": {
            "input_sha256": inputs,
            "source_result_sha256": _sha(trial / "result.json"),
            "source_reward": raw_rewards["reward"],
            "non_submission": non_submission,
        },
    }


def replay_jobs(
    jobs: list[Path],
    tasks_root: Path,
    expected_tasks: set[str],
    output_dir: Path,
    non_submissions: set[str],
    verifier_dir: Path = VERIFIER_DIR,
) -> dict[str, dict[str, float]]:
    """Write a new scoring view; never write into the source jobs."""
    destination = output_dir.resolve()
    if destination.exists() or any(
        destination.is_relative_to(job.resolve()) for job in jobs
    ):
        raise ValueError(
            f"replay output must be new and outside the source jobs: {output_dir}"
        )
    if not jobs or not expected_tasks or len({job.name for job in jobs}) != len(jobs):
        raise ValueError("replay needs a task manifest and uniquely named source jobs")
    queue = []
    confirmed = set()
    for job in jobs:
        seen = set()
        for trial in sorted(job.glob("scenario-*__*")):
            saved = _read_json(trial / "result.json")
            task = saved["task_name"].split("__", 1)[-1]
            if task in seen:
                raise ValueError(f"duplicate trial for {job.name}/{task}")
            if task not in expected_tasks or trial.name.split("__", 1)[0] != task:
                raise ValueError(
                    f"unexpected trial for {job.name}/{task}: {trial.name}"
                )
            seen.add(task)
            ident = f"{job.name}/{task}"
            if ident in non_submissions:
                confirmed.add(ident)
            queue.append((job.name, trial, task, saved, ident in non_submissions))
        if seen != expected_tasks:
            raise ValueError(
                f"missing tasks in {job.name}: {sorted(expected_tasks - seen)}"
            )
    if confirmed != non_submissions:
        raise ValueError(
            f"unknown non-submissions: {sorted(non_submissions - confirmed)}"
        )

    verifier = {name: _sha(verifier_dir / name) for name in ("grade.py", "matching.py")}
    results = []
    scores: dict[str, dict[str, float]] = {}
    for run, trial, task, saved, non_submission in queue:
        key = tasks_root / task / "tests/ground_truth.yaml"
        derived = _replay_trial(trial, saved, key, verifier_dir, non_submission)
        derived["offline_replay"]["verifier_sha256"] = verifier
        scores.setdefault(run, {})[task] = derived["verifier_result"]["rewards"][
            "reward"
        ]
        results.append((Path(run) / trial.name / "result.json", derived))
    output_dir.mkdir(parents=True)
    for path, record in results:
        path = output_dir / path
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    return scores


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=Path, nargs="+", required=True)
    parser.add_argument("--tasks-root", type=Path, required=True)
    parser.add_argument("--scenarios-file", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--non-submission", action="append", default=[], metavar="RUN/TASK"
    )
    args = parser.parse_args()
    try:
        scores = replay_jobs(
            args.jobs,
            args.tasks_root,
            read_task_manifest(args.scenarios_file),
            args.output_dir,
            set(args.non_submission),
        )
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    for run, tasks in scores.items():
        print(
            f"{run}: {len(tasks)} scores, mean {sum(tasks.values()) / len(tasks):.6f}"
        )


if __name__ == "__main__":
    main()
