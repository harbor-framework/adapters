"""Score a snapshot of the game sidecar captured after the agent stops."""

import argparse
import json
import os
from pathlib import Path
from urllib.request import urlopen

SNAPSHOT = Path("/tmp/arc_verifier_snapshot.json")
ACTION_LOG = Path("/logs/game/action_log.jsonl")


def reward(progress, baseline_actions, total_levels, start_level=0):
    actions_per_level = progress.get("actions_per_level", [])
    n_levels = max(total_levels, len(actions_per_level))
    denom = sum(range(1, n_levels + 1))
    numer = 0.0
    completed_weight = 0
    for idx, actions in enumerate(actions_per_level):
        baseline = baseline_actions[idx] if idx < len(baseline_actions) else 1
        level_score = min((baseline / actions) ** 2, 1.15) if actions > 0 else 0.0
        weight = idx + 1
        numer += weight * level_score
        if level_score > 0:
            completed_weight += weight
    efficiency = min(numer / denom, completed_weight / denom) if denom else 0.0
    return {
        "score": max(0, progress["levels_completed"] - start_level),
        "is_win": int(progress["state"] == "win"),
        "efficiency": round(efficiency, 4),
    }


def read_runtime(runtime_url):
    snapshot = {}
    for route in ("health", "progress"):
        with urlopen(f"{runtime_url.rstrip('/')}/{route}", timeout=10) as response:
            snapshot[route] = json.load(response)
    return snapshot


def validate_action_log(path, game_id, progress):
    if not path.exists():
        return
    # Keep only the final record in memory, even on long trajectories.
    last = None
    with path.open() as log:
        for line in log:
            if line.strip():
                last = line
    if last is None:
        raise ValueError("Empty action log")
    record = json.loads(last)
    if record["game_id"] != game_id:
        raise ValueError("Action log game ID differs from scoring metadata")
    for key in ("state", "levels_completed", "total_actions", "actions_per_level"):
        if record[key] != progress[key]:
            raise ValueError(f"Final action log and snapshot disagree on {key}")


def verify(runtime_url, scoring_path, output_dir, *, snapshot=SNAPSHOT, action_log=ACTION_LOG):
    output_dir.mkdir(parents=True, exist_ok=True)
    for name in ("reward.json", "reward.txt"):
        (output_dir / name).unlink(missing_ok=True)
    try:
        scoring = json.loads(scoring_path.read_text())
        data = read_runtime(runtime_url) if runtime_url else json.loads(snapshot.read_text())
        health, progress = data["health"], data["progress"]
        if health["ok"] is not True or progress["ok"] is not True:
            raise ValueError("Runtime rejected health or progress")
        if health["game_id"] != scoring["game_id"]:
            raise ValueError("Verifier and runtime game IDs differ")
        if progress["state"] not in {"not_finished", "game_over", "win"}:
            raise ValueError("Invalid game state")
        for key in ("levels_completed", "total_actions"):
            if type(progress[key]) is not int or progress[key] < 0:
                raise ValueError(f"Invalid progress counter: {key}")
        spans = progress["actions_per_level"]
        if (
            not isinstance(spans, list)
            or len(spans) != progress["levels_completed"]
            or any(type(span) is not int or span < 0 for span in spans)
        ):
            raise ValueError("Invalid per-level action counts")
        if not runtime_url:
            validate_action_log(action_log, scoring["game_id"], progress)
        result = reward(
            progress,
            scoring["baseline_actions"],
            len(scoring["baseline_actions"]),
            int(os.environ.get("ARC_START_LEVEL", "0")),
        )
        (output_dir / "metrics.json").write_text(
            json.dumps({"state": progress["state"], "total_actions": progress["total_actions"]})
            + "\n"
        )
        (output_dir / "reward.json").write_text(json.dumps(result, indent=2) + "\n")
    except Exception as exc:
        (output_dir / "reward.json").unlink(missing_ok=True)
        (output_dir / "metrics.json").write_text(
            json.dumps({"state": "error", "error": f"{type(exc).__name__}: {exc}"}) + "\n"
        )
        raise
    print(json.dumps(result))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--runtime-url", help="Read a live runtime for standalone testing")
    source.add_argument("--snapshot", type=Path, default=SNAPSHOT)
    parser.add_argument("--action-log", type=Path, default=ACTION_LOG)
    parser.add_argument("--scoring", type=Path, default=Path(__file__).with_name("scoring.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("/logs/verifier"))
    args = parser.parse_args()
    verify(
        args.runtime_url,
        args.scoring,
        args.output_dir,
        snapshot=args.snapshot,
        action_log=args.action_log,
    )
