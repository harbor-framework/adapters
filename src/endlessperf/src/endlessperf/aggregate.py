# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Harbor uv-script metric for a single attempt per task."""

import argparse
import json
import math
import statistics
from pathlib import Path


def aggregate(rows):
    complete = [row for row in rows if row is not None]
    result = {
        "completed": len(complete),
        "missing": len(rows) - len(complete),
        "passed": sum(row["reward"] for row in complete),
    }
    if (
        complete
        and len(complete) == len(rows)
        and all("ratio" in row for row in complete)
    ):
        ratios = [row["ratio"] for row in complete]
        if any(not math.isfinite(x) or x <= 0 for x in ratios):
            raise ValueError("Invalid EndlessPerf speed ratio")
        key = "endlessperf" if len(rows) == 46 else "subset_score"
        result[key] = 1000 * statistics.geometric_mean(ratios)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("-i", type=Path, required=True)
    parser.add_argument("-o", type=Path, required=True)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.i.read_text().splitlines()]
    args.o.write_text(json.dumps(aggregate(rows), allow_nan=False))
