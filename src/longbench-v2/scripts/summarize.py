#!/usr/bin/env python3
"""
Summarize a Harbor job on LongBench v2 the way the official result.py does:
overall accuracy plus accuracy by difficulty (easy/hard) and length
(short/medium/long), and additionally by domain.

Unlike a naive mean over verifier outputs, this reports the trial accounting
explicitly:

  attempted  = trial directories in the job (one per task x attempt)
  scored     = trials with a reward that Harbor considers valid
  failed     = attempted - scored, split into
               - trial exception (environment/agent/verifier crashed)
               - verifier ran but wrote no reward
               - the trial's result.json is unreadable
               - graded, but Harbor marked the reward invalid (reward_valid =
                 false: an API/transport error such as a rate limit or a
                 connection failure happened before grading; Harbor leaves these
                 out of the job mean, and so does this script)

Accuracy is reported two ways: over *scored* trials (what result.py would
compute from the predictions it was given) and over *attempted* trials with
failures counted as wrong (the conservative number).

Usage:
    python src/longbench-v2/scripts/summarize.py jobs/<job-id> [jobs/<job-id> ...]
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path


def _load_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def collect(job_dirs: list[Path]) -> tuple[list[dict], list[dict]]:
    """Return (scored_rows, failed_rows). Each row carries task metadata when known."""
    scored: list[dict] = []
    failed: list[dict] = []
    for job_dir in job_dirs:
        # A trial directory holds a *trial-level* result.json (it names its task:
        # `task_name` / `trial_name`) next to a config.json. Job directories also
        # have result.json + config.json, but a job result has `stats` /
        # `n_total_trials` and no `task_name`, so they are skipped; this lets a
        # parent directory of several jobs be passed without the job summaries
        # being counted as trials.
        trial_dirs = []
        unreadable = []
        for p in job_dir.rglob("result.json"):
            d = p.parent
            if d == job_dir or not (d / "config.json").is_file():
                continue
            r = _load_json(p)
            if r is None:
                # Unreadable result.json: decide trial vs. job from config.json
                # (a trial config names its `task` / `trial_name`, a job config
                # has `tasks` / `n_attempts`) or from the trial directory layout,
                # and count a trial as failed rather than dropping it silently.
                cfg = _load_json(d / "config.json") or {}
                is_trial = (
                    "trial_name" in cfg or "task" in cfg or (d / "agent").is_dir() or (d / "verifier").is_dir()
                )
                if is_trial and not ("tasks" in cfg or "n_attempts" in cfg):
                    unreadable.append(d)
                continue
            if "task_name" in r or "trial_name" in r:
                trial_dirs.append(d)
        for trial_dir in sorted(set(unreadable)):
            failed.append(
                {"trial": trial_dir.name, "task_name": None, "domain": None, "difficulty": None,
                 "length": None, "status": None, "failure": "result.json missing or unreadable"}
            )
        for trial_dir in sorted(set(trial_dirs)):
            trial = _load_json(trial_dir / "result.json") or {}
            verifier = _load_json(trial_dir / "verifier" / "result.json")
            reward = None
            if verifier is not None and "reward" in verifier:
                reward = float(verifier["reward"])
            else:
                rewards = (trial.get("verifier_result") or {}).get("rewards") or {}
                if "reward" in rewards and rewards["reward"] is not None:
                    reward = float(rewards["reward"])
            exc = trial.get("exception_info") or {}
            exc_type = exc.get("exception_type") or exc.get("type") if exc else None
            meta = {
                "trial": trial_dir.name,
                "task_name": trial.get("task_name"),
                "domain": (verifier or {}).get("domain"),
                "difficulty": (verifier or {}).get("difficulty"),
                "length": (verifier or {}).get("length"),
                "status": (verifier or {}).get("status"),
            }
            if exc_type:
                meta["exception"] = exc_type
            if reward is None:
                meta["failure"] = (
                    f"exception: {exc_type or 'unknown'}" if exc else "verifier produced no reward"
                )
                failed.append(meta)
            elif trial.get("reward_valid") is False:
                # Harbor graded the trial but an error with has_valid_reward=False
                # (API rate limit / connection error / ...) makes the reward invalid.
                meta["reward"] = reward
                meta["failure"] = f"reward invalid: {exc_type or 'unknown'}"
                failed.append(meta)
            else:
                meta["reward"] = reward
                scored.append(meta)
    return scored, failed


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    job_dirs = [Path(p) for p in sys.argv[1:]]
    scored, failed = collect(job_dirs)
    attempted = len(scored) + len(failed)
    if attempted == 0:
        raise SystemExit("No trials found (expected <job>/<trial>/result.json).")

    n_exc = sum(1 for f in failed if f["failure"].startswith("exception"))
    n_invalid = sum(1 for f in failed if f["failure"].startswith("reward invalid"))
    n_unreadable = sum(1 for f in failed if f["failure"].startswith("result.json"))
    print(f"attempted trials : {attempted}")
    print(f"scored trials    : {len(scored)}")
    print(
        f"failed trials    : {len(failed)}  (trial exceptions: {n_exc}, "
        f"verifier without reward: {len(failed) - n_exc - n_invalid - n_unreadable}, "
        f"reward invalid: {n_invalid}, unreadable result: {n_unreadable})"
    )
    if failed:
        print("  failed:")
        for f in failed:
            print(f"    {f['trial']:<48s} {f['failure']}")
    with_exc = [r for r in scored if r.get("exception")]
    if with_exc:
        # Scored with a valid reward although an exception was recorded (e.g. a
        # safety refusal, which Harbor grades as a normal 0).
        print("  scored trials with a recorded exception:")
        for r in with_exc:
            print(f"    {r['trial']:<48s} {r['exception']} (reward {r['reward']})")
    print()

    def acc(group: list[dict]) -> float:
        return sum(r["reward"] for r in group) / len(group) if group else float("nan")

    correct = sum(r["reward"] for r in scored)
    print(f"{'accuracy (scored)':<44s} n={len(scored):4d}  acc={100 * acc(scored):6.2f}%")
    print(f"{'accuracy (attempted, failures = 0)':<44s} n={attempted:4d}  acc={100 * correct / attempted:6.2f}%")
    for key in ("difficulty", "length", "domain"):
        buckets: dict[str, list[dict]] = defaultdict(list)
        for r in scored:
            buckets[str(r.get(key))].append(r)
        for name in sorted(buckets):
            print(f"  {key + '=' + name:<42s} n={len(buckets[name]):4d}  acc={100 * acc(buckets[name]):6.2f}%")

    unparsed = sum(1 for r in scored if r.get("status") not in (None, "answered"))
    print(f"\nscored trials with unparseable/missing answers: {unparsed}")


if __name__ == "__main__":
    main()
