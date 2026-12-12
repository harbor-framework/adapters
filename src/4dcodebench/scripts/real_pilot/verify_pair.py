#!/usr/bin/env python3
"""Verify one original-scorer run against one Harbor trial on the same submission.

By default (--mode diagnostic) the trial is a staged diagnostic task replayed by Harbor's
oracle agent. With --mode agent --agent <name> [--model <model>] it is a real agent's trial
of the normal task; only the harbor_trial check differs (agent_trial_problems).

    python scripts/real_pilot/verify_pair.py --case real/<case> --variant smoke \\
        --submission <submission dir> --original <original run dir> --trial <harbor trial dir> --json out.json

<original run dir> is what run_original_score.sh writes: `results/` (the scorer's
reward.json, reward.detail.json) and `workspace.before.json` / `workspace.after.json`
(the SHA-256 of every file of the scored workspace before and after scoring).
<harbor trial dir> is `harbor trial start --trials-dir ... --trial-name ...`'s trial.

Checks; the pair passes only if every one holds:

    same_submission_original   the workspace the original scorer read equals the submission,
                               file for file, before and after scoring
    same_submission_harbor     the world/ and solution/ Harbor collected from the agent (and
                               re-created for the verifier) equal the submission, file for file
    harbor_trial               result.json has no exception; the staged solve.sh reported the
                               submission; verifier/reward.json holds finite numbers only
    exact_agreement            4dcodebench-compare at atol 0: every reward key's reading is the
                               same state or the same number on both sides, and the gate
                               verdicts (status, gate_failure) are equal
    reward_conversion          Harbor's reward.json == rewards.convert() of the Harbor scorer
                               output == rewards.convert() of the original scorer output, and
                               4dcodebench_readings.json holds convert()'s record

Also reported, without failing the pair: every reward.detail.json key whose value differs
between the sides (mount paths and timings are expected), and each key's reading state.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

ADAPTER = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ADAPTER / "src"))

from harbor_4dcodebench.compare import compare, load  # noqa: E402
from harbor_4dcodebench.rewards import REWARD_KEYS, convert  # noqa: E402


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def tree(root: Path) -> dict[str, str]:
    if not root.is_dir():
        return {}
    return {p.relative_to(root).as_posix(): sha256(p) for p in sorted(root.rglob("*")) if p.is_file()}


def submitted(root: Path) -> dict[str, str]:
    return {f"{top}/{rel}": d for top in ("world", "solution") for rel, d in tree(root / top).items()}


def state(value) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "number" if math.isfinite(value) else "non-finite"
    return str(value)


def differing_detail_keys(a: dict, b: dict, prefix: str = "") -> list[str]:
    keys = []
    for key in sorted(set(a) | set(b)):
        x, y = a.get(key, "<missing>"), b.get(key, "<missing>")
        if isinstance(x, dict) and isinstance(y, dict):
            keys += differing_detail_keys(x, y, f"{prefix}{key}.")
        elif x != y:
            keys.append(f"{prefix}{key}")
    return keys


def agent_trial_problems(result: dict, agent: str, model: str | None, harbor_reward: dict | None,
                         configured_name: str | None = None) -> list[str]:
    """--mode agent: the trial is a real agent's run of a NORMAL task (not a staged diagnostic one).

    An agent-side exception (a timeout, a non-zero exit) is recorded, not a failure: the
    verifier still scored what the agent left, and that is what both sides must agree on.
    It fails the pair only when the verifier produced no reward.
    """
    problems = []
    config = result.get("config") or {}
    configured = config.get("agent") or {}
    if configured.get("name") != (configured_name or agent) or (result.get("agent_info") or {}).get("name") != agent:
        problems.append(f"the trial's agent is {configured.get('name')!r}/"
                        f"{(result.get('agent_info') or {}).get('name')!r}, expected {(configured_name or agent)!r}/{agent!r}")
    if model is not None and configured.get("model_name") != model:
        problems.append(f"the trial's model is {configured.get('model_name')!r}, expected {model!r}")
    task_path = str(((config.get("task") or {}).get("path")) or "")
    if "-diag-" in str(result.get("task_name") or "") or "-diag-" in task_path:
        problems.append(f"agent mode on a staged diagnostic task: {result.get('task_name')}")
    rewards = (result.get("verifier_result") or {}).get("rewards")
    if harbor_reward is not None and rewards != harbor_reward:
        problems.append("result.json verifier_result.rewards != verifier/reward.json")
    if result.get("exception_info") and harbor_reward is None:
        problems.append(f"trial exception and no verifier reward: {json.dumps(result['exception_info'])[:500]}")
    return problems


def agent_trial_record(result: dict) -> dict:
    """What the agent run was, for the report: agent, version, model, usage, exception, times."""
    def span(name):
        times = result.get(name) or {}
        return {"started_at": times.get("started_at"), "finished_at": times.get("finished_at")}
    configured = (result.get("config") or {}).get("agent") or {}
    exception = result.get("exception_info")
    return {
        "task_name": result.get("task_name"),
        "agent": (result.get("agent_info") or {}).get("name"),
        "agent_version": (result.get("agent_info") or {}).get("version"),
        "model_name": configured.get("model_name"),
        "model_info": (result.get("agent_info") or {}).get("model_info"),
        "agent_kwargs": configured.get("kwargs"),
        "agent_result": result.get("agent_result"),
        "agent_completed_without_exception": not exception,
        "exception_type": (exception or {}).get("exception_type") if isinstance(exception, dict) else None,
        "agent_execution": span("agent_execution"),
        "verifier": span("verifier"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", required=True)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--submission", type=Path, required=True)
    parser.add_argument("--original", type=Path, required=True)
    parser.add_argument("--trial", type=Path, required=True)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--mode", choices=("diagnostic", "agent"), default="diagnostic",
                        help="diagnostic (default): a staged -diag- task replayed by the oracle agent; "
                             "agent: a real agent's trial of the normal task (see agent_trial_problems)")
    parser.add_argument("--agent", help="--mode agent: the expected agent name (e.g. codex)")
    parser.add_argument("--model", help="--mode agent: the expected model name, as passed to harbor -m")
    parser.add_argument("--agent-config-name", help="--mode agent: the -a value recorded in config.agent.name when it "
                        "differs from the agent's own name (an import path, e.g. "
                        "harbor_4dcodebench.codex_workspace_write:CodexWorkspaceWrite)")
    args = parser.parse_args(argv)
    if args.mode == "agent" and not args.agent:
        parser.error("--mode agent needs --agent")
    checks: dict[str, list[str]] = {}
    report: dict = {"case": args.case, "variant": args.variant, "original": str(args.original),
                    "trial": str(args.trial)}

    expected = submitted(args.submission)
    report["submitted_files"] = len(expected)

    problems = []
    for when in ("before", "after"):
        record = args.original / f"workspace.{when}.json"
        if not record.is_file():
            problems.append(f"no {record.name}")
        elif json.loads(record.read_text(encoding="utf-8")) != expected:
            problems.append(f"the scored workspace {when} scoring differs from the submission")
    checks["same_submission_original"] = problems

    collected = submitted(args.trial / "artifacts" / "workspace")
    problems = []
    if collected != expected:
        diff = sorted(set(collected) ^ set(expected)) or sorted(k for k in collected if collected[k] != expected[k])
        problems.append(f"Harbor's collected world/solution differ from the submission: {diff[:10]}")
    checks["same_submission_harbor"] = problems

    problems = []
    result = json.loads((args.trial / "result.json").read_text(encoding="utf-8")) \
        if (args.trial / "result.json").is_file() else None
    if result is None:
        problems.append("no result.json")
    reward_file = args.trial / "verifier" / "reward.json"
    harbor_reward = json.loads(reward_file.read_text(encoding="utf-8")) if reward_file.is_file() else None
    if args.mode == "diagnostic":
        if result is not None and result.get("exception_info"):
            problems.append(f"trial exception: {json.dumps(result['exception_info'])[:500]}")
        agent_log = "\n".join(p.read_text(encoding="utf-8", errors="replace")
                              for p in sorted((args.trial / "agent").rglob("*.txt"))) if (args.trial / "agent").is_dir() else ""
        if f"diagnostic: submitted the {args.variant} submission" not in agent_log:
            problems.append("the staged solve.sh did not report the submission (agent/*.txt)")
    elif result is not None:
        problems += agent_trial_problems(result, args.agent, args.model, harbor_reward, args.agent_config_name)
        report["agent_trial"] = agent_trial_record(result)
    if harbor_reward is None:
        failure = args.trial / "verifier" / "4dcodebench_failure.txt"
        problems.append("no verifier/reward.json" + (f": {failure.read_text()[:500]}" if failure.is_file() else ""))
    elif any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in harbor_reward.values()):
        problems.append(f"non-finite Harbor rewards: {harbor_reward}")
    checks["harbor_trial"] = problems

    original = load(args.original / "results")
    harbor = load(args.trial / "verifier" / "4dcodebench" / "results")
    rows, mismatches = compare(original, harbor, atol=0.0)
    checks["exact_agreement"] = mismatches
    report["rows"] = rows

    problems = []
    from_harbor, record = convert(*harbor)
    from_original, _ = convert(*original)
    if harbor_reward != from_harbor:
        problems.append(f"reward.json != convert(Harbor scorer output): {harbor_reward} vs {from_harbor}")
    if from_harbor != from_original:
        problems.append("convert() differs between the two sides' scorer outputs")
    readings_file = args.trial / "verifier" / "4dcodebench_readings.json"
    if not readings_file.is_file():
        problems.append("no verifier/4dcodebench_readings.json")
    else:
        readings = json.loads(readings_file.read_text(encoding="utf-8"))
        if {k: readings.get(k) for k in record} != record:
            problems.append("4dcodebench_readings.json does not hold convert()'s record")
    checks["reward_conversion"] = problems
    report["harbor_reward"] = harbor_reward

    report["states"] = {key: state(original[0].get(key)) for key in REWARD_KEYS}
    report["causes"] = {key: (original[1].get("causes") or {}).get(key) for key in REWARD_KEYS}
    report["status"] = original[1].get("status")
    report["gate_failure"] = original[1].get("gate_failure")
    report["detail_keys_differing"] = differing_detail_keys(original[1], harbor[1])
    report["checks"] = checks
    report["passed"] = not any(checks.values())
    text = json.dumps(report, indent=2, sort_keys=True)
    if args.json:
        args.json.write_text(text + "\n", encoding="utf-8")
    for name, found in checks.items():
        print(f"{'ok  ' if not found else 'FAIL'} {name}" + "".join(f"\n     {p}" for p in found))
    print(f"{args.case} {args.variant}: {'PASSED' if report['passed'] else 'FAILED'}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
