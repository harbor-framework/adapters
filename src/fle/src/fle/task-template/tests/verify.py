"""Read the private authoritative result. Infrastructure errors leave no reward."""

import json
import math
from pathlib import Path


def validate_result(result: dict) -> dict[str, float]:
    throughput, quota = result["throughput"], result["quota"]
    if not result.get("task_key"):
        raise ValueError("Service result has no task identity")
    for value in (throughput, quota):
        if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
            raise ValueError("Invalid numeric result from FLE service")
    if quota <= 0:
        raise ValueError("Invalid quota")
    return {
        "reward": float(throughput >= quota),
        "throughput": float(throughput),
        "throughput_proportion": min(throughput / quota, 1.0),
    }


def verify(result: dict, expected: dict) -> dict[str, float]:
    if result.get("done") is not True:
        raise ValueError("Episode was not finalized")
    if (
        result["task_key"] != expected["task_key"]
        or result["quota"] != expected["quota"]
    ):
        raise ValueError("Wrong task or quota")
    return validate_result(result)


def main() -> None:
    output = Path("/logs/verifier")
    output.mkdir(parents=True, exist_ok=True)
    for name in ("reward.txt", "reward.json"):
        (output / name).unlink(missing_ok=True)
    result = json.loads(Path("/opt/bridge/result.json").read_text())
    expected = json.loads(Path("/tests/expected.json").read_text())
    rewards = verify(result, expected)
    (output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    (output / "reward.json").write_text(json.dumps(rewards) + "\n")


if __name__ == "__main__":
    main()
