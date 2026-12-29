# /// script
# dependencies = []
# ///
"""Harbor uv-script metric for TLAPS-Bench proof-unit micro coverage."""

import argparse
import json
from pathlib import Path


def aggregate(records: list[dict | None]) -> dict[str, float | int]:
    """Sum trusted targets before dividing, as in evaluator.score.proof_unit_score."""
    trusted = total = complete = scored = 0
    for record in records:
        if not record or "proof_units" not in record:
            # Harbor infrastructure failures and checker errors need retry.
            continue
        k, n = record["trusted_proof_units"], record["proof_units"]
        if not (
            type(k) is int
            and type(n) is int
            and 0 <= k <= n
            and n > 0
            and record["reward"] == k / n
            and record.get("module_complete", k == n) == (k == n)
        ):
            raise ValueError(f"Inconsistent proof-unit counts: {record}")
        trusted += k
        total += n
        complete += int(k == n)
        scored += 1

    result = {}
    if scored:
        result.update(
            proof_unit_score=trusted / total,
            module_pass_rate=complete / scored,
            trusted_proof_units=trusted,
            proof_units=total,
        )
    result.update(scored_modules=scored, excluded_modules=len(records) - scored)
    return result


def job_records(directory: Path) -> list[dict | None]:
    """Reject incomplete jobs and avoid pooling agents, retries or repetitions."""
    summary = json.loads((directory / "result.json").read_bytes())
    trials = [json.loads(p.read_bytes()) for p in directory.glob("*/result.json")]
    if not summary.get("finished_at") or len(trials) != summary["n_total_trials"]:
        raise ValueError("Expected a finished job and one result file per trial")
    if summary.get("stats", {}).get("n_retries", 0):
        raise ValueError("Expected a single attempt per module without retries")
    if not trials or len({r["task_name"] for r in trials}) != len(trials):
        raise ValueError("Expected one trial per module from a single Harbor run")
    if any(r.get("agent_info") != trials[0].get("agent_info") for r in trials):
        raise ValueError("Expected a single agent and model for all trials")
    # Harbor 0.32 persists reward_valid and excludes invalid rewards before
    # invoking metrics. Older versions pass all available verifier results.
    return [
        (r.get("verifier_result") or {}).get("rewards")
        if r.get("reward_valid", True)
        else None
        for r in trials
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("-i", "--input", type=Path, help="Harbor rewards JSONL")
    inputs.add_argument(
        "--job-dir", type=Path, help="One completed single-agent Harbor job"
    )
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    try:
        if args.input:
            records = [json.loads(line) for line in args.input.read_text().splitlines()]
        else:
            records = job_records(args.job_dir)
        result = json.dumps(aggregate(records), indent=2)
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
    if args.output:
        args.output.write_text(result + "\n")
    else:
        print(result)


if __name__ == "__main__":
    main()
