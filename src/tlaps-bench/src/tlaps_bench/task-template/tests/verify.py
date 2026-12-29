"""Verify the single transferred module against the untouched benchmark."""

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/opt/tlaps-bench/src")
from common.verification_budget import (  # noqa: E402
    VERIFICATION_RESULT_PREFIX,
    VerificationPolicy,
)
from evaluator.proof_module_result import (  # noqa: E402
    MODULE_RESULT_PREFIX,
    parse_module_result_json,
    validate_verification_metrics,
)

LOGS = Path("/logs/verifier")


def record(stdout: str, prefix: str) -> str:
    matches = [
        s.removeprefix(prefix) for s in stdout.splitlines() if s.startswith(prefix)
    ]
    if len(matches) != 1:
        raise ValueError(f"Expected one {prefix!r} record, got {len(matches)}")
    return matches[0].strip()


def score(trusted: int, total: int) -> int:
    rewards = {
        "reward": trusted / total,
        "trusted_proof_units": trusted,
        "proof_units": total,
        "module_complete": int(trusted == total),
    }
    print(f"Trusted proof units: {trusted}/{total}")
    (LOGS / "reward.json").write_text(json.dumps(rewards) + "\n")
    (LOGS / "reward.txt").write_text(f"{trusted / total}\n")
    return 0 if trusted == total else 1


def verify(target: Path) -> int:
    policy = VerificationPolicy.from_dict(
        json.loads(os.environ["TLAPS_VERIFICATION_POLICY"])
    )
    total = len(policy.proof_unit_ids)
    if target.is_symlink() or not target.is_file():
        print("Missing or invalid submission", file=sys.stderr)
        return score(0, total)

    process = subprocess.run(
        [
            "/usr/local/bin/check_proof_bin",
            target.name,
            "--mode",
            "proof-from-scratch",
            "--no-container",
            "--no-cache",
            "--no-git-track",
            "--benchmark-dir",
            "/benchmark",
            "--canonical-replay-required",
            "--timeout",
            str(policy.effective_timeout_secs),
            "--check-cpus",
            str(policy.cpus),
            "--output",
            str(LOGS / "check.result"),
        ],
        cwd=target.parent,
        text=True,
        stdout=subprocess.PIPE,
    )
    print(process.stdout, end="")
    metrics = json.loads(record(process.stdout, VERIFICATION_RESULT_PREFIX))
    validate_verification_metrics(metrics, policy.proof_unit_ids)
    if metrics["policy"] != policy.as_dict():
        raise ValueError("Unexpected verification policy")
    sany = record(process.stdout, "SANY-STATUS:")
    if sany not in {"valid", "invalid", "unavailable"}:
        raise ValueError("Unexpected SANY status")
    lines = process.stdout.splitlines()
    if (
        process.returncode == 3
        and any(line.startswith("CHECK-TIMEOUT:") for line in lines)
        and not any(line.startswith(MODULE_RESULT_PREFIX) for line in lines)
    ):
        # A timeout during either SANY pass is scored, including when the
        # candidate parsed but the canonical input has yet to be validated.
        return score(0, total)

    # The upstream parser re-computes dependency-closed trust. A raw PASS
    # relying on an unproved helper or sibling gets no credit.
    result = parse_module_result_json(
        record(process.stdout, MODULE_RESULT_PREFIX), policy.proof_unit_ids
    )
    if (
        result["sany_status"] != sany
        or result["verification"]["policy"] != metrics["policy"]
    ):
        raise ValueError("Inconsistent verification records")
    if result["complete"] != (process.returncode == 0):
        raise ValueError("Exit status and trusted proof coverage disagree")
    (LOGS / "module_result.json").write_text(json.dumps(result, indent=2) + "\n")
    if process.returncode not in (0, 1):
        verdicts = {u["raw_verdict"] for u in result["units"]}
        if process.returncode != 3 or not verdicts & {
            "TIMEOUT",
            "BUDGET_EXHAUSTED",
            "NOT_STARTED",
        }:
            raise ValueError(f"Unexpected checker exit {process.returncode}")
    return score(len(result["trusted_proof_unit_ids"]), total)


if __name__ == "__main__":
    sys.exit(verify(Path(sys.argv[1])))
