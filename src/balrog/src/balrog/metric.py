"""Harbor uv-script metric. No task names or access to the simulation required."""
import argparse
import json
import math
from pathlib import Path
from statistics import fmean

ENVIRONMENTS = ("babyai", "babaisai", "textworld", "crafter", "nle", "minihack")


def compute(rows):
    groups = {name: [] for name in ENVIRONMENTS}
    completed = missing = 0
    for row in rows:
        if row is None:
            missing += 1
            continue
        idx, value, done = row["environment_id"], row["reward"], row["episode_complete"]
        if type(idx) is not int or not 0 <= idx < len(ENVIRONMENTS):
            raise ValueError("Unknown environment")
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("Invalid native progression")
        if type(done) is not int or done not in (0, 1):
            raise ValueError("Invalid completion flag")
        groups[ENVIRONMENTS[idx]].append(value)
        completed += done
    means = {name: fmean(values) for name, values in groups.items() if values}
    # Harbor computes incremental metrics too. Never fill absent games with zero.
    overall = {"balrog_score": fmean(means.values())} if len(means) == 6 and not missing else {}
    return {**overall, **means, "environments": len(means), "graded": sum(map(len, groups.values())),
            "completed": completed, "missing": missing}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("-i", type=Path, required=True)
    parser.add_argument("-o", type=Path, required=True)
    args = parser.parse_args()
    with args.i.open() as stream:
        args.o.write_text(json.dumps(compute(map(json.loads, stream))), encoding="utf-8")
