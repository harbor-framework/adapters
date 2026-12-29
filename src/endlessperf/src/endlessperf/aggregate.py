# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Harbor uv-script metric for a single attempt per task."""

import argparse
import json
import math
import os
import statistics
from pathlib import Path

FULL_SUITE_SIZE = 46


def aggregate(rows, expected_tasks=FULL_SUITE_SIZE):
    # Harbor 0.31 filters out trials without rewards before calling the metric.
    if not 1 <= expected_tasks <= FULL_SUITE_SIZE or len(rows) > expected_tasks:
        raise ValueError(
            f"Invalid expected task count {expected_tasks} for {len(rows)} rows "
            f"in the {FULL_SUITE_SIZE}-task release"
        )
    complete = [row for row in rows if row is not None]
    result = {
        "completed": len(complete),
        "missing": expected_tasks - len(complete),
        "passed": sum(row["reward"] for row in complete),
    }
    if not result["missing"] and all("ratio" in row for row in complete):
        ratios = [row["ratio"] for row in complete]
        if any(not math.isfinite(x) or x <= 0 for x in ratios):
            raise ValueError("Invalid EndlessPerf speed ratio")
        key = "endlessperf" if expected_tasks == FULL_SUITE_SIZE else "subset_score"
        result[key] = 1000 * statistics.geometric_mean(ratios)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("-i", type=Path, required=True)
    parser.add_argument("-o", type=Path, required=True)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.i.read_text().splitlines()]
    expected = int(os.environ.get("ENDLESSPERF_EXPECTED_TASKS", FULL_SUITE_SIZE))
    args.o.write_text(json.dumps(aggregate(rows, expected), allow_nan=False))
