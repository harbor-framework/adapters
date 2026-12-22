"""Aggregate Harbor job results with the Table 2 scoring rule.

One job directory is one run of the selected split for one agent. With --pool, the given
job directories together are one run. A complete run has exactly one outcome per cell.

A trial is graded if the verifier wrote a reward after the integrity judge returned two valid
verdicts. A graded trial that failed counts as 1x, as in the paper. A trial without valid
verdicts is ungraded, a trial without any verifier outcome is an error, and a run that recomputes
the PyTorch quality reference is not a benchmark trial; all of them are listed and none enters a
mean. An unresolved attempt blocks the aggregate even if another attempt succeeded. A trial
whose two sandboxes had different GPUs, or a GPU of another type than the task asks
for, is listed with its GPUs, and it still enters the means.
"""

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean, stdev

from .adapter import MODELS, SCENARIOS, SPLITS

SEED_PAIRS = SPLITS["full"]
TASK_RE = re.compile(
    r"(?:^|/)inferencebench-(?P<scenario>[a-z])-(?P<model>[a-z0-9-]+)-(?P<agent>\d+)-(?P<eval>\d+)$"
)
STATUSES = ("valid", "failed", "ungraded", "error", "reference", "agent_failure")
BLOCKERS = ("missing", "repeated", "unexpected", "invalid_rewards", "unresolved")
GATES = ("eval_valid", "speed_pass", "quality_pass")
FLAGS = ("contamination_detected", "disallowed_use_detected")


def sample_sem(values: list[float]) -> float | None:
    n = len(values)
    if n < 2:
        return None
    return stdev(values) / math.sqrt(n)


def geomean(values: list[float]) -> float:
    return math.exp(mean(math.log(value) for value in values))


def read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def finite_number(value: object) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def check_reward(rewards: dict) -> str:
    """Check the writer's invariants. Older results can lack the diagnostic keys."""
    reward = rewards.get("reward")
    if not finite_number(reward) or reward <= 0:
        return "expected a finite positive reward"
    if "valid" not in rewards:
        return "missing valid flag"
    for key in ("valid", "judge_valid", *GATES, *FLAGS):
        if key in rewards and (not finite_number(rewards[key]) or rewards[key] not in (0, 1)):
            return f"invalid {key} flag"
    for key in ("speedup", "primary_metric"):
        if key in rewards and (not finite_number(rewards[key]) or rewards[key] < 0):
            return f"invalid {key}"
    valid = rewards["valid"] == 1
    speedup = rewards.get("speedup")
    primary = rewards.get("primary_metric")
    if valid and speedup is not None and not math.isclose(reward, speedup):
        return "reward differs from speedup"
    if not valid and reward != 1:
        return "a judged failure must score 1x"
    if primary is not None and speedup is not None and (primary > 0) != (speedup > 0):
        return "inconsistent primary metric and speedup"
    measured = speedup if speedup is not None else primary
    if valid and (measured == 0 or any(rewards.get(key) == 1 for key in FLAGS)):
        return "valid trial with zero measurement or judge flag"
    if (valid or measured) and any(rewards.get(key) == 0 for key in GATES):
        return "positive measurement with a failed gate"
    if not valid and measured and not any(rewards.get(key) == 1 for key in FLAGS):
        return "positive measurement marked failed without a judge flag"
    return ""


def gpu_problems(environment: dict | None) -> str:
    """What the verifier's environment record says is wrong with the trial's GPUs, if anything."""
    if environment is None:
        return ""
    problems = []
    same = environment.get("same_hardware_as_agent_sandbox")
    if isinstance(same, dict):
        differs = [field for field, value in same.items() if value is False]
        if differs:
            problems.append(f"the agent's sandbox had another GPU ({', '.join(differs)} differ)")
    expected = environment.get("expected_gpu")
    if isinstance(expected, dict):
        wanted = " or ".join(str(gpu_type) for gpu_type in expected.get("types") or [])
        for sandbox, owner in (("verifier", "the verifier's"), ("agent_sandbox", "the agent's")):
            if expected.get(sandbox) is False:
                problems.append(f"{owner} GPU is not {wanted}")
    return "; ".join(problems)


def quality_ratio(metrics: dict | None) -> float | None:
    """Expose near misses, even on a failed gate. Only the evaluator decides pass/fail."""
    gate = metrics
    for field in ("quality_check", "datasets", "mmlu_pro"):
        if not isinstance(gate, dict):
            return None
        gate = gate.get(field)
    if not isinstance(gate, dict):
        return None
    observed, baseline = gate.get("observed_accuracy"), gate.get("baseline_accuracy")
    if not all(finite_number(x) and 0 <= x <= 1 for x in (observed, baseline)) or not baseline:
        return None
    ratio = observed / baseline
    return ratio if math.isfinite(ratio) else None


def load_trials(job_dir: Path, *, strict: bool = False) -> list[dict]:
    """Return one record per InferenceBench trial of a Harbor job.

    Harbor writes a trial's result to <job>/<trial>/result.json, and the verifier's own files
    to <job>/<trial>/verifier/. Files of the same names deeper in a trial directory are the
    agent's, so they are not read.
    """
    records = []
    if strict:
        for trial in job_dir.glob("inferencebench-*"):
            if trial.is_dir() and not (trial / "result.json").is_file():
                raise ValueError(f"{trial}: missing trial result")
    for path in sorted(job_dir.glob("*/result.json")):
        result = read_json(path)
        match = TASK_RE.search(str((result or {}).get("task_name") or ""))
        if match is None:
            if strict:
                raise ValueError(f"{path}: unreadable or unexpected trial")
            print(f"{path}: not an InferenceBench trial, skipped", file=sys.stderr)
            continue
        agent = result.get("agent_info") or {}
        agent_config = (result.get("config") or {}).get("agent") or {}
        model = (agent.get("model_info") or {}).get("name")
        record = {
            "trial": str(path.parent),
            "quality_ratio": quality_ratio(read_json(path.parent / "verifier/metrics.json")),
            "agent": " ".join(str(part) for part in (agent.get("name"), model) if part),
            "agent_import": agent_config.get("import_path"),
            "agent_version": (agent_config.get("kwargs") or {}).get("version") or agent.get("version"),
            "installed_version": agent.get("version"),
            "scenario": match["scenario"],
            "model": match["model"],
            "seed_pair": f"{match['agent']}:{match['eval']}",
            "status": "error",
            "reward": None,
            "note": str((result.get("exception_info") or {}).get("exception_type") or "no reward"),
            "gpu": gpu_problems(read_json(path.parent / "verifier" / "environment.json")),
        }
        verifier = result.get("verifier_result")
        rewards = verifier.get("rewards") if isinstance(verifier, dict) else None
        logs = path.parent / "verifier"
        ungraded = read_json(logs / "ungraded.json")
        agent_env = agent_config.get("env") or {}
        if agent_env.get("INFERENCE_BENCH_ORACLE") == "pytorch-reference":
            record.update(status="reference", note="recomputes the PyTorch quality reference")
        elif (logs / "evaluation_timeout.json").exists():
            record.update(note="verifier deadline exhausted", invalid=rewards is not None)
        elif rewards is not None and result.get("reward_valid", True) is not True:
            record.update(note="Harbor did not mark the reward valid", invalid=True)
        elif rewards is not None and (logs / "ungraded.json").exists():
            record.update(note="both a reward and ungraded.json", invalid=True)
        elif rewards is not None and not isinstance(rewards, dict):
            record.update(note="malformed rewards", invalid=True)
        elif rewards is not None and (problem := check_reward(rewards)):
            record.update(note=problem, invalid=True)
        elif rewards is not None and rewards.get("judge_valid") == 1:
            valid = rewards.get("valid") == 1
            record.update(
                status="valid" if valid else "failed",
                reward=float(rewards["reward"]),
                speedup=rewards.get("speedup"),
                primary_metric=rewards.get("primary_metric"),
                note="" if valid else "counted as 1x",
            )
        elif rewards is not None:
            # No verifier of this adapter writes such a reward any more.
            record.update(
                status="ungraded",
                speedup=rewards.get("speedup"),
                note="the reward was written without a valid judge verdict",
            )
        elif ungraded is not None:
            record.update(
                status="ungraded",
                judge=ungraded.get("judge"),
                evaluated=ungraded.get("evaluated"),
                speedup=ungraded.get("speedup") if finite_number(ungraded.get("speedup")) else None,
                note=str(ungraded.get("reason") or ungraded.get("judge") or "no valid judge verdict"),
            )
        records.append(record)
    return records


def summarize(records: list[dict], split: str = "full", *, scenarios: tuple[str, ...] = SCENARIOS) -> dict:
    """Aggregate one agent's trials as Table 2 does.

    A scenario's value is the mean over seed pairs, and the aggregate is the geometric mean of the
    four scenario values. The aggregate's SEM is computed over seed pairs, from each seed pair's
    geometric mean over scenarios. Only the offline parity comparison can attribute an
    agent-caused loss of the task directory. It never creates a verifier reward.
    """
    cells: dict[tuple[str, str], list[float]] = defaultdict(list)
    outcomes: dict[str, list[dict]] = defaultdict(list)
    seed_pairs = SPLITS[split]
    unexpected = []
    unresolved = []
    for record in records:
        if record["seed_pair"] not in seed_pairs or record["scenario"] not in scenarios or record["model"] not in MODELS:
            unexpected.append(f"{record['scenario']} {record['model']} {record['seed_pair']}")
        elif record["status"] in ("valid", "failed", "agent_failure"):
            value = 1.0 if record["status"] == "agent_failure" else record["reward"]
            cells[record["seed_pair"], record["scenario"]].append(value)
            outcomes[record["scenario"]].append(record)
        elif record["status"] != "reference" and not record.get("replaced_by"):
            unresolved.append(f"{record['trial']} ({record['status']}: {record['note']})")
    count = {status: sum(record["status"] == status for record in records) for status in STATUSES}
    summary = {
        "split": split,
        "n_trials": len(records),
        "n_graded": count["valid"] + count["failed"],
        "n_valid": count["valid"],
        "n_failed": count["failed"],
        "n_agent_failures": count["agent_failure"],
        "n_ungraded": count["ungraded"],
        "n_errors": count["error"],
        "n_reference": count["reference"],
        "unexpected": unexpected,
        "unresolved": unresolved,
        "invalid_rewards": [record["trial"] for record in records if record.get("invalid")],
        "missing": [
            f"{scenario} {pair}"
            for pair in seed_pairs
            for scenario in scenarios
            if not cells[pair, scenario]
        ],
        "gpu_warnings": [
            f"{record['scenario']} {record['seed_pair']}: {record['gpu']}" for record in records if record["gpu"]
        ],
        "repeated": [
            f"{scenario} {pair}"
            for pair in seed_pairs
            for scenario in scenarios
            if len(cells[pair, scenario]) > 1
        ],
        "scenarios": {},
        "trials": [
            {
                "trial": record["trial"],
                "cell": f"{record['scenario']} {record['seed_pair']}",
                **{key: record.get(key) for key in ("status", "reward", "speedup", "primary_metric", "note", "gpu")},
                **{key: record[key] for key in ("quality_ratio", "decision", "replaced_by") if key in record},
            }
            for record in records
        ],
    }
    for scenario in scenarios:
        values = [value for pair in seed_pairs for value in cells[pair, scenario]]
        if values:
            rows = sorted(outcomes[scenario], key=lambda row: seed_pairs.index(row["seed_pair"]))
            summary["scenarios"][scenario] = {
                "mean": mean(values),
                "sem": sample_sem(values),
                "runs": values,
                "primary_metrics": [row.get("primary_metric") for row in rows],
                "quality_ratios": [row.get("quality_ratio") for row in rows],
                "valid_rate": mean(int(row["status"] == "valid") for row in rows),
            }
    if not any(summary[key] for key in BLOCKERS):
        per_seed = [geomean([cells[pair, scenario][0] for scenario in scenarios]) for pair in seed_pairs]
        summary["aggregate"] = {
            "mean": geomean([summary["scenarios"][scenario]["mean"] for scenario in scenarios]),
            "sem": sample_sem(per_seed),
            "seed_pairs": per_seed,
        }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("job_dirs", nargs="+", type=Path, help="Harbor job directories")
    parser.add_argument("--split", choices=SPLITS, default="full", help="Expected task grid")
    parser.add_argument(
        "--pool",
        action="store_true",
        help="treat the job directories together as one run, for a run that was launched in stages",
    )
    args = parser.parse_args()
    runs = (
        [(" + ".join(str(job_dir) for job_dir in args.job_dirs), args.job_dirs)]
        if args.pool
        else [(str(job_dir), [job_dir]) for job_dir in args.job_dirs]
    )
    complete = True
    for name, job_dirs in runs:
        by_agent: dict[str, list[dict]] = defaultdict(list)
        for job_dir in job_dirs:
            try:
                for record in load_trials(job_dir, strict=args.split == "parity"):
                    name_key = record["agent"]
                    if record["agent_import"]:
                        name_key += f" ({record['agent_import']})"
                    by_agent[name_key].append(record)
            except ValueError as exc:
                parser.error(str(exc))
        if not by_agent:
            print(f"{name}: no InferenceBench trials found", file=sys.stderr)
            complete = False
        for agent, records in sorted(by_agent.items()):
            summary = summarize(records, args.split)
            print(json.dumps({"job": name, "agent": agent, **summary}, indent=2, allow_nan=False))
            for key, problem in (
                ("missing", "have no graded trial"),
                ("repeated", "have more than one graded trial"),
                ("unexpected", "fall outside the selected split"),
                ("invalid_rewards", "have invalid rewards"),
                ("unresolved", "have unresolved attempts"),
            ):
                if summary[key]:
                    complete = False
                    print(
                        f"{name} {agent}: no aggregate, because these cells {problem}: "
                        f"{', '.join(summary[key])}",
                        file=sys.stderr,
                    )
            for row in summary["trials"]:
                if row["status"] in ("ungraded", "error", "reference"):
                    print(f"{name} {agent}: {row['status']}: {row['trial']}: {row['note']}", file=sys.stderr)
                if row["gpu"]:
                    print(f"{name} {agent}: GPU: {row['trial']}: {row['gpu']}; counted all the same", file=sys.stderr)
    sys.exit(0 if complete else 1)


if __name__ == "__main__":
    main()
