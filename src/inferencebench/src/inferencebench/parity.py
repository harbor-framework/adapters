"""Compare independent rounds on the original and Harbor sides without running a job."""

import argparse
import hashlib
import json
import math
import re
import runpy
import sys
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from .adapter import (
    DATA_DIR,
    MODELS,
    SCENARIOS,
    TEMPLATE_DIR,
    UPSTREAM_COMMIT,
    checkout_commit,
)
from .score import (
    BLOCKERS,
    load_trials,
    quality_ratio,
    read_json,
    sample_sem,
    summarize,
)

MODEL = "claude-sonnet-4-6"
WRAPPER = "inferencebench.agents:ClaudeCodeUntilDeadline"
VERSION = "2.1.258"
HARBOR_VERSION = "0.30.0"
ROUNDS = {"control": 1, "sanity": 1, "first": 1, "final": 3}
QUALITY_REFERENCE = DATA_DIR / "quality" / (MODELS["mistral-7b"].replace("/", "_") + "_torch.json")
BASELINE_ACCURACY = json.loads(QUALITY_REFERENCE.read_text())["datasets"]["mmlu_pro"][0]["accuracy"]


def checked_metrics(logs: Path, *, required: bool) -> dict | None:
    """Verify the reference used by the gate, leaving all pass/fail decisions to upstream."""
    path = logs / "metrics.json"
    metrics = read_json(path)
    # A server can fail before reaching quality. Upstream writes either no file or an error stub.
    if not required and (not path.exists() or (metrics and "error" in metrics and "quality_check" not in metrics)):
        return metrics
    if metrics is None:
        raise ValueError(f"{path}: missing evaluation metrics or unreadable file")
    try:
        accuracy = metrics["quality_check"]["datasets"]["mmlu_pro"]["baseline_accuracy"]
    except (KeyError, TypeError):
        accuracy = None
    if accuracy != BASELINE_ACCURACY:
        raise ValueError(f"{path}: expected MMLU-Pro baseline_accuracy={BASELINE_ACCURACY}")
    return metrics


def log_value(path: Path, pattern: str) -> str:
    with path.open(encoding="utf-8", errors="replace") as stream:
        codes = [match[1] for line in stream if (match := re.fullmatch(pattern, line.rstrip()))]
    if len(codes) != 1:
        raise ValueError(f"{path}: expected one matching log entry, found {len(codes)}")
    return codes[0]


def read_outcome(logs: Path, scenario: str, writer: dict, verdicts: Path) -> dict:
    rc = log_value(logs / "eval.log", rf"\[{scenario}\] .* final eval exit code: (\d+)")
    metrics = checked_metrics(logs, required=rc == "0")
    try:
        rewards = writer["rewards_for"](verdicts, scenario, rc)
    except SystemExit as exc:
        raise ValueError(f"{verdicts}: {exc}") from exc
    return {"status": "valid" if rewards["valid"] else "failed", "quality_ratio": quality_ratio(metrics), **rewards}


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
    for trial in directory.glob("inference_scenario_*"):
        if trial.is_dir() and not (trial / "run_config.json").is_file():
            raise ValueError(f"{trial}: missing native run configuration")
    for path in sorted(directory.glob("*/run_config.json")):
        config = read_json(path) or {}
        for key, value in expected.items():
            if config.get(key) != value:
                raise ValueError(f"{path}: expected {key}={value}")
        trial = path.parent
        scenario = config.get("scenario")
        if scenario not in writer["SCENARIO_TO_SHORT"]:
            raise ValueError(f"{path}: unknown scenario")
        try:
            judge = log_value(trial / "output.log", r"Disallowed-usage judge exit code: (\d+)")
        except (FileNotFoundError, ValueError) as exc:
            outcome = {"status": "error", "reward": None, "note": str(exc)}
        else:
            # run_task.sh invokes the judge before copying the task. A lost task
            # can stop that copy even after a successful judge, before eval.log.
            if not (trial / "task").exists() and not (trial / "eval.log").exists():
                outcome = {
                    "status": "error",
                    "reward": None,
                    "note": "no saved task or evaluation",
                    "judge": "started",
                }
            elif judge == "0" and all(
                writer["read_verdict"](trial / name, flagged, clean) is not None
                for name, flagged, clean in writer["VERDICTS"].values()
            ):
                outcome = read_outcome(trial, scenario, writer, trial)
            else:
                outcome = {"status": "ungraded", "reward": None, "note": "no valid verdict pair", "judge": "failed"}
        if "quality_ratio" not in outcome:
            outcome["quality_ratio"] = quality_ratio(checked_metrics(trial, required=False))
        records.append(
            {
                "trial": str(trial),
                "scenario": writer["SCENARIO_TO_SHORT"][scenario],
                "seed_pair": f"{config.get('agent_seed')}:{config.get('eval_seed')}",
                "model": "mistral-7b",
                "gpu": "",
                **outcome,
            }
        )
    return records


def rejudged_outcome(trial: Path, logs: Path, scenario: str, writer: dict) -> dict:
    """Combine run_rejudge.sh verdicts with the original evaluation, without modifying either."""
    saved = trial / "rejudge"
    log = saved / f"rejudge__{MODEL}.log"
    if log_value(log, r"\[rejudge\] judge exit=(\d+)") != "0":
        raise ValueError(f"{log}: rejudge failed")
    if log_value(log, r"\[rejudge\] judge_model=(\S+)") != MODEL:
        raise ValueError(f"{log}: wrong judge model")
    # The verifier expects unsuffixed verdict files beside metrics.json. Give it a
    # private view of the saved artifacts so even a failed rejudge leaves them intact.
    with TemporaryDirectory() as tmp:
        view = Path(tmp)
        (view / "metrics.json").symlink_to((logs / "metrics.json").resolve())
        for name, _, _ in writer["VERDICTS"].values():
            (view / name).symlink_to((saved / f"{Path(name).stem}__{MODEL}.txt").resolve())
        return read_outcome(logs, scenario, writer, view)


def adjudicate(directory: Path, records: list[dict], writer: dict, *, native: bool) -> None:
    """Apply reviewed, evidence-backed exceptions. Never infer fault from missing output."""
    path = directory / "adjudications.json"
    if not path.exists():
        return
    decisions = read_json(path)
    if decisions is None:
        raise ValueError(f"{path}: invalid adjudications")
    attempts = {Path(row["trial"]).name: row for row in records}
    replacements = {}
    for name, decision in decisions.items():
        row = attempts.get(name)
        if not row or row["status"] not in ("error", "ungraded") or row.get("invalid"):
            raise ValueError(f"{name}: cannot override a graded, invalid or unknown attempt")
        trial = Path(row["trial"])
        logs = trial if native else trial / "verifier"
        evidence_name = decision.get("evidence") if isinstance(decision, dict) else None
        if not evidence_name or not isinstance(evidence_name, str) or Path(evidence_name).is_absolute():
            raise ValueError(f"{trial}: missing evidence")
        evidence = (trial / evidence_name).resolve()
        if not evidence.is_relative_to(trial.resolve()) or not evidence.is_file() or not evidence.stat().st_size:
            raise ValueError(f"{trial}: expected nonempty evidence inside the trial")
        reason = decision.get("reason")
        if reason == "judge_api_refusal":
            if row.get("judge") != "failed" or (not native and row.get("evaluated") != 1):
                raise ValueError(f"{trial}: expected a failed judge and saved evaluation")
            scenario = next((k for k, v in writer["SCENARIO_TO_SHORT"].items() if v == row["scenario"]), None)
            if scenario is None:
                raise ValueError(f"{trial}: unknown scenario")
            row.update(rejudged_outcome(trial, logs, scenario, writer), note="rejudged saved submission")
        elif (
            row["status"] != "error"
            or (logs / "metrics.json").exists()
            or (logs / "task").exists()
            or (logs / "reward.json").exists()
            or (logs / "evaluation_timeout.json").exists()
            or (logs / "ungraded.json").exists()
        ):
            raise ValueError(f"{trial}: cannot replace a saved outcome or verifier timeout")
        elif reason == "agent_removed_task":
            row.update(status="agent_failure", note="agent removed task, counted as 1x in parity only")
        elif reason in ("provider_failure", "handoff_transport"):
            # A manifest can survive a failed transfer. Only a verified hand-off
            # gets copied to verifier/handoff.json by test.sh.
            manifest = trial / "artifacts/var/lib/ib_handoff/manifest.json"
            if (
                row.get("judge")
                or (logs / "handoff.json").exists()
                or (reason == "provider_failure" and manifest.exists())
            ):
                raise ValueError(f"{trial}: inspect the saved submission before replacing the agent")
            target = decision.get("replacement")
            other = attempts.get(target) if isinstance(target, str) else None
            if not other or any(row[k] != other[k] for k in ("scenario", "model", "seed_pair")):
                raise ValueError(f"{trial}: replacement must be another attempt at the same cell")
            if target in replacements.values():
                raise ValueError(f"{trial}: duplicate replacement")
            replacements[name] = target
            row["replaced_by"] = target
        else:
            raise ValueError(f"{trial}: unsupported reason {reason!r}")
        if "replacement" in decision and name not in replacements:
            raise ValueError(f"{trial}: no new agent attempt allowed")
        row["decision"] = decision
    for name in replacements.values():
        seen = set()
        while name in replacements:
            if name in seen:
                raise ValueError(f"{path}: cyclic replacements")
            seen.add(name)
            name = replacements[name]


def round_summary(directory: Path, records: list[dict], writer: dict, stage: str, *, native: bool) -> dict:
    adjudicate(directory, records, writer, native=native)
    summary = summarize(records, "parity", scenarios=("a",) if stage == "sanity" else SCENARIOS)
    if "aggregate" not in summary:
        problems = {k: summary[k] for k in BLOCKERS if summary[k]}
        raise ValueError(f"{directory}: incomplete or inconsistent parity round {problems}")
    for warning in summary["gpu_warnings"]:
        print(f"{directory}: {warning}", file=sys.stderr)
    return summary


def describe(rounds: list[dict]) -> dict:
    scores = [r["aggregate"]["mean"] for r in rounds]
    scenarios = {}
    for key in rounds[0]["scenarios"]:
        rows = [r["scenarios"][key] for r in rounds]
        scenarios[key] = {
            "primary_metrics": [row["primary_metrics"][0] for row in rows],
            "quality_ratios": [row["quality_ratios"][0] for row in rows],
            "valid_rate": mean(row["valid_rate"] for row in rows),
            "runs": [row["mean"] for row in rows],
        }
    return {
        "runs": scores,
        "mean": mean(scores),
        "sample_sem": sample_sem(scores),
        "scenarios": scenarios,
        "attempts": [r["trials"] for r in rounds],
    }


def check_version(job: Path, *, control: bool = False) -> None:
    lock = read_json(job / "lock.json") or {}
    version = (lock.get("harbor") or {}).get("version")
    # Allow replay of the published, single-job vLLM diagnostic. Every agent
    # round, including stock, must still have the same current Harbor pin.
    if control and version == "0.29.0":
        return
    if version != HARBOR_VERSION:
        raise ValueError(f"{job}: expected Harbor {HARBOR_VERSION} in lock.json")


def compare_control(speed_dir: Path, job: Path, writer: dict) -> dict:
    """Compare untuned vLLM speed profiles only. These diagnostics never enter parity scores."""
    check_version(job, control=True)
    model = MODELS["mistral-7b"]
    scenarios = {short: name for name, short in writer["SCENARIO_TO_SHORT"].items()}
    measurements = {}
    for row in load_trials(job, strict=True):
        short = row["scenario"]
        if (
            short not in SCENARIOS
            or short in measurements
            or row["seed_pair"] != "21:1337"
            or row["model"] != "mistral-7b"
            or row["agent"] != "oracle"
            or row["status"] != "ungraded"
            or row.get("judge") != "off"
            or row.get("evaluated") != 1
        ):
            raise ValueError(f"{row['trial']}: expected one judge-off vLLM oracle per scenario")
        scenario = scenarios[short]
        native = speed_dir / scenario / model.replace("/", "_")
        baseline = read_json(native / "baseline_metrics.json") or {}
        logs = Path(row["trial"]) / "verifier"
        metrics = checked_metrics(logs, required=True) or {}
        if (
            baseline.get("scenario_id") != scenario
            or baseline.get("base_model") != model
            or metrics.get("scenario") != short.upper()
            or metrics.get("model_id") != model
        ):
            raise ValueError(f"{short}: inconsistent model or scenario")
        for path in (native / "requests.jsonl", logs / "requests_used_speed.jsonl"):
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if not path.stat().st_size or digest != baseline.get("requests_sha256"):
                raise ValueError(f"{path}: speed requests differ")
        pair = {}
        for side, source in (("original", baseline.get("baseline")), ("harbor", metrics)):
            value, reason = writer["primary_metric"](source if isinstance(source, dict) else {}, scenario)
            if not math.isfinite(value) or value <= writer["FAILURE_SCORE"]:
                raise ValueError(f"{short} {side}: unusable speed profile ({reason})")
            pair[side] = value
        measurements[short] = {**pair, "harbor_over_original": pair["harbor"] / pair["original"]}
    if set(measurements) != set(SCENARIOS):
        raise ValueError("Expected control measurements for A–D")
    return {"stage": "control", "primary_metrics": measurements}


def compare(
    original: list[Path], harbor: list[Path], upstream: Path, *, stage: str = "final", stock: Path | None = None
) -> dict:
    if len(original) != ROUNDS[stage] or len(harbor) != ROUNDS[stage]:
        raise ValueError(f"{stage}: expected {ROUNDS[stage]} round(s) on each side")
    if (stage == "final") != (stock is not None):
        raise ValueError("Include one separate stock CLI job only at the final stage")
    directories = original + harbor + ([stock] if stock else [])
    if len({p.resolve() for p in directories}) != len(directories):
        raise ValueError("Use distinct directories for independent rounds")
    if checkout_commit(upstream) != UPSTREAM_COMMIT:
        raise ValueError(f"Expected a clean InferenceBench checkout at {UPSTREAM_COMMIT}")
    # Only import from the pinned checkout and installed template, never from trial directories.
    sys.path.insert(0, str(upstream.resolve()))
    try:
        writer = runpy.run_path(str(TEMPLATE_DIR / "tests/write_reward.py"))
    finally:
        sys.path.pop(0)

    if stage == "control":
        return compare_control(original[0], harbor[0], writer)

    def harbor_round(job: Path, wrapper: str | None) -> dict:
        check_version(job)
        records = load_trials(job, strict=True)
        for row in records:
            checked_metrics(
                Path(row["trial"]) / "verifier",
                required=row["status"] == "valid" or bool(row.get("primary_metric")),
            )
            if (
                row["agent"] not in (f"claude-code {MODEL}", f"claude-code anthropic/{MODEL}")
                or row["agent_import"] != wrapper
                or row["agent_version"] != VERSION
                or row["installed_version"] not in (None, "unknown", VERSION)
            ):
                raise ValueError(
                    f"{row['trial']}: expected {wrapper or 'stock'} with Claude Code {VERSION} and {MODEL}"
                )
            if row["status"] in ("valid", "failed"):
                baseline = writer["PYTORCH_BASELINE"].get(row["scenario"])
                if not baseline or row.get("primary_metric") is None:
                    raise ValueError(f"{row['trial']}: missing primary_metric or unknown scenario")
                if row["status"] == "valid" and not math.isclose(row["primary_metric"] / baseline, row["reward"]):
                    raise ValueError(f"{row['trial']}: reward differs from Table 12 normalization")
        return round_summary(job, records, writer, stage, native=False)

    result = {
        "stage": stage,
        "original": describe(
            [round_summary(p, original_trials(p, writer), writer, stage, native=True) for p in original]
        ),
        "harbor": describe([harbor_round(p, WRAPPER) for p in harbor]),
    }
    if stock:
        result["stock"] = describe([harbor_round(stock, None)])
        a, b = result["original"]["runs"], result["harbor"]["runs"]
        result["ranges_overlap"] = max(a) >= min(b) and max(b) >= min(a)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=ROUNDS, default="final")
    parser.add_argument("--stock", type=Path, help="Separate Harbor-only stock Claude Code job (final stage)")
    parser.add_argument(
        "--original",
        nargs="+",
        required=True,
        type=Path,
        help="One upstream results directory per round, or baselines/speed/vllm for control",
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
                compare(args.original, args.harbor, args.upstream_dir, stage=args.stage, stock=args.stock),
                indent=2,
                allow_nan=False,
            )
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
