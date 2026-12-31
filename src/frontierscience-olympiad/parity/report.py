"""Paired accuracy report for complete runs created by run.sh."""
import json
import statistics as st
import sys
import tomllib
from pathlib import Path


def read(path):
    return json.loads(path.read_text())


def harbor_reward(row, path):
    # Unknown exceptions require review even if Harbor's fallback allows grading.
    from harbor.models.trial.error_policy import ERROR_POLICIES

    if row["reward_valid"] is not True or row["verifier_environment_mode"] != "separate":
        raise ValueError(f"Invalid verification: {path}")
    error = row["exception_info"]
    if error is not None:
        policy = ERROR_POLICIES.get(error["exception_type"])
        if not policy or policy.should_retry or not policy.should_grade or not policy.has_valid_reward:
            raise ValueError(f"Investigate failed trial: {path}")
    reward = row["verifier_result"]["rewards"]["reward"]
    if type(reward) not in (int, float) or reward not in (0, 1):
        raise ValueError(f"Non-binary reward: {path}")
    return reward


def paired(root, phase, index):
    tasks = root / f"tasks-{phase}"
    ids = {p.parent.name: tomllib.loads(p.read_text())["metadata"]["inspect_id"]
           for p in tasks.glob("*/task.toml")}
    if len(set(ids.values())) != len(ids) or len(ids) != (10 if phase == "pilot" else 100):
        raise ValueError("Invalid task set")
    left, right, exceptions = {}, {}, {}
    for path in (root / f"{phase}-inspect-{index}").glob("*/grading.json"):
        row = read(path)
        key = path.parent.name
        if (row["id"] != ids.get(key) or type(row["reward"]) not in (int, float)
                or row["reward"] not in (0, 1)):
            raise ValueError(path)
        left[key] = row["reward"]
    for path in (root / f"{phase}-harbor-{index}").glob("*/result.json"):
        row = read(path)
        key = row["task_name"].split("/")[-1]
        if key in right:
            raise ValueError(f"Duplicate Harbor trial: {path}")
        right[key] = harbor_reward(row, path)
        if row["exception_info"] is not None:
            exceptions[key] = row["exception_info"]["exception_type"]
    if left.keys() != ids.keys() or right.keys() != ids.keys():
        raise ValueError(f"Incomplete pair {index}: Inspect {len(left)}, Harbor {len(right)}")
    return dict(inspect=st.mean(left.values()), harbor=st.mean(right.values()),
                harbor_graded_exceptions=exceptions,
                inspect_only=sorted(k for k in ids if left[k] > right[k]),
                harbor_only=sorted(k for k in ids if right[k] > left[k]))


def report(root, phase, count):
    if phase not in ("pilot", "full") or count < 1:
        raise ValueError("Expected pilot or full and a positive pair count")
    rows = [paired(root, phase, i + 1) for i in range(count)]
    result = {"pairs": rows}
    if count >= 2:
        for side in ("inspect", "harbor"):
            scores = [r[side] for r in rows]
            result[side] = dict(mean=st.mean(scores), sem=st.stdev(scores)/count**0.5,
                                low=min(scores), high=max(scores))
        a, b = result["inspect"], result["harbor"]
        result["ranges_overlap"] = max(a["low"], b["low"]) <= min(a["high"], b["high"])
    return result


if __name__ == "__main__":
    print(json.dumps(report(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])), indent=2))
