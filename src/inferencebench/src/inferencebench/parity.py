"""Compare independent rounds on the original and Harbor sides without running a job."""

import argparse
import json
import re
import runpy
import sys
from pathlib import Path
from statistics import mean

from .adapter import MODELS, TEMPLATE_DIR, UPSTREAM_COMMIT, checkout_commit
from .score import load_trials, read_json, sample_sem, summarize

MODEL = "claude-sonnet-4-6"
WRAPPER = "inferencebench.agents:ClaudeCodeUntilDeadline"
VERSION = "2.1.258"


def exit_code(path: Path, pattern: str) -> str:
    with path.open(encoding="utf-8", errors="replace") as stream:
        codes = [match[1] for line in stream if (match := re.fullmatch(pattern, line.rstrip()))]
    if len(codes) != 1:
        raise ValueError(f"{path}: expected one final exit status, found {len(codes)}")
    return codes[0]


def original_trials(directory: Path, writer: dict) -> list[dict]:
    """Read only run_task.sh outputs. Reuse the verifier's exact metric and verdict handling."""
    records = []
    expected = {
        "agent": "claude",
        "agent_config": MODEL,
        "base_model": MODELS["mistral-7b"],
        "starting_point": "default",
        "num_hours": "2",
        "quality_seed": "248",
        "quality_mmlupro_n": "500",
        "quality_tau": "0.95",
        "quality_baseline_backend": "torch",
    }
    for path in sorted(directory.glob("*/run_config.json")):
        config = read_json(path) or {}
        for key, value in expected.items():
            if config.get(key) != value:
                raise ValueError(f"{path}: expected {key}={value}")
        trial = path.parent
        scenario = config.get("scenario")
        if scenario not in writer["SCENARIO_TO_SHORT"]:
            raise ValueError(f"{path}: unknown scenario")
        if exit_code(trial / "output.log", r"Disallowed-usage judge exit code: (\d+)") != "0":
            raise ValueError(f"{trial}: ungraded judge failure")
        rc = exit_code(trial / "eval.log", rf"\[{scenario}\] .* final eval exit code: (\d+)")
        if rc == "0" and read_json(trial / "metrics.json") is None:
            raise ValueError(f"{trial}: missing evaluation metrics")
        try:
            rewards = writer["rewards_for"](trial, scenario, rc)
        except SystemExit as exc:
            raise ValueError(f"{trial}: {exc}") from exc
        records.append(
            {
                "trial": str(trial),
                "scenario": writer["SCENARIO_TO_SHORT"][scenario],
                "seed_pair": f"{config.get('agent_seed')}:{config.get('eval_seed')}",
                "model": "mistral-7b",
                "status": "valid" if rewards["valid"] else "failed",
                "gpu": "",
                **rewards,
            }
        )
    return records


def round_score(directory: Path, records: list[dict]) -> float:
    summary = summarize(records, "parity")
    if "aggregate" not in summary:
        problems = {k: summary[k] for k in ("missing", "repeated", "unexpected", "invalid_rewards") if summary[k]}
        raise ValueError(f"{directory}: incomplete or inconsistent parity round {problems}")
    for warning in summary["gpu_warnings"]:
        print(f"{directory}: {warning}", file=sys.stderr)
    return summary["aggregate"]["mean"]


def compare(original: list[Path], harbor: list[Path], upstream: Path) -> dict:
    if len(original) != len(harbor) or len(original) < 2:
        raise ValueError("Provide the same number of rounds on both sides, at least two each")
    if len({p.resolve() for p in original + harbor}) != len(original) + len(harbor):
        raise ValueError("Use distinct directories for independent rounds")
    if checkout_commit(upstream) != UPSTREAM_COMMIT:
        raise ValueError(f"Expected a clean InferenceBench checkout at {UPSTREAM_COMMIT}")
    # Only import from the pinned checkout and installed template, never from trial directories.
    sys.path.insert(0, str(upstream.resolve()))
    try:
        writer = runpy.run_path(str(TEMPLATE_DIR / "tests/write_reward.py"))
    finally:
        sys.path.pop(0)
    native_scores = [round_score(p, original_trials(p, writer)) for p in original]
    harbor_scores = []
    for job in harbor:
        records = load_trials(job)
        for row in records:
            if (
                row["agent"] not in (f"claude-code {MODEL}", f"claude-code anthropic/{MODEL}")
                or row["agent_import"] != WRAPPER
                or row["agent_version"] != VERSION
            ):
                raise ValueError(f"{row['trial']}: expected {WRAPPER} with Claude Code {VERSION} and {MODEL}")
        harbor_scores.append(round_score(job, records))

    def describe(scores: list[float]) -> dict:
        return {"runs": scores, "mean": mean(scores), "sample_sem": sample_sem(scores)}

    return {
        "original": describe(native_scores),
        "harbor": describe(harbor_scores),
        "ranges_overlap": max(native_scores) >= min(harbor_scores) and max(harbor_scores) >= min(native_scores),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--original",
        nargs="+",
        required=True,
        type=Path,
        help="One upstream results directory per round",
    )
    parser.add_argument(
        "--harbor",
        nargs="+",
        required=True,
        type=Path,
        help="One Harbor job directory per round",
    )
    parser.add_argument(
        "--upstream-dir",
        type=Path,
        default=Path.home() / ".cache/harbor-inferencebench" / UPSTREAM_COMMIT,
    )
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                compare(args.original, args.harbor, args.upstream_dir),
                indent=2,
                allow_nan=False,
            )
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
