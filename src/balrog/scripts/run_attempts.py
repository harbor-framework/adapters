"""Launch independent episodes on one side of a parity round. Dry run by default."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

from prepare_parity import task_inventory
from parity_launch import (ENVIRONMENTS, PROJECT, file_sha256, read_json, select_episodes,
                           validate_dataset, load_settings, harbor_version)


def save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)


def run_command(cmd, run, task):
    try:
        code = subprocess.run(cmd, check=False).returncode
    except (KeyboardInterrupt, OSError) as exc:
        save(run / "failure.json", {"task_id": task, "return_code": 130 if isinstance(exc, KeyboardInterrupt) else 1,
                                    "exception": type(exc).__name__})
        raise
    save(run / ("failure.json" if code else "completed.json"), {"task_id": task, "return_code": code})
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True, help="Prepared single-environment parity split")
    parser.add_argument("--environment", choices=ENVIRONMENTS, required=True)
    parser.add_argument("--side", choices=["native", "harbor"], required=True)
    parser.add_argument("--round", type=int, choices=[1, 2, 3], required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--plan", type=Path, default=PROJECT / "parity/plan.proposed.json")
    parser.add_argument("--settings", type=Path, default=PROJECT / "parity/settings.proposed.json")
    parser.add_argument("--replace", metavar="TASK_ID")
    parser.add_argument("--reason", choices=["provider", "host", "deadline", "collection"])
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    episodes, scope = select_episodes(args.environment, "parity", selection_plan=args.plan)
    ids = scope["task_ids"]
    if bool(args.replace) != bool(args.reason) or (args.replace and args.replace not in ids):
        parser.error("A replacement needs a selected task ID and its infrastructure failure reason")
    plan = read_json(args.plan)
    profile = plan["primary_experiment"]
    _, settings = load_settings(args.settings)
    if settings["settings_file_sha256"] != profile["settings_file_sha256"] or harbor_version() != profile["harbor_version"]:
        parser.error("Settings or Harbor version differ from the experiment plan")
    root = args.root.resolve() / f"round-{args.round}" / args.environment / args.side
    validate_dataset(args.dataset, episodes)
    ledger = {"side": args.side, "round": args.round, "ids": ids, "manifest": scope["manifest_sha256"],
              "plan": file_sha256(args.plan), "settings": file_sha256(args.settings),
              "runner": file_sha256(PROJECT / "src/balrog/parity_runner.py"),
              "inputs": {task: task_inventory(args.dataset / task) for task in ids}}
    if not args.live:
        print(json.dumps(ledger, indent=2))
        return
    root.mkdir(parents=True, exist_ok=True)
    index = root / "attempts.json"
    if not index.exists():
        save(index, ledger)
    if read_json(index) != ledger:
        parser.error("Cannot mix protocol revisions")
    failed = []
    for task in ([args.replace] if args.replace else ids):
        first = root / task / "attempt-1"
        if args.replace:
            if (first / "completed.json").exists() or not read_json(first / "failure.json")["return_code"]:
                parser.error("Only failed attempts can be replaced")
        elif first.exists():
            latest = first.with_name("attempt-2")
            if not ((latest if latest.exists() else first) / "completed.json").exists():
                failed.append(task)
            continue
        run = first.with_name("attempt-2") if args.replace else first
        run.mkdir(parents=True, exist_ok=False)
        if args.replace:
            save(run / "replacement.json", {"reason": args.reason, "task_id": task})
        save(run / "ids.json", [task])
        cmd = [sys.executable, str(PROJECT / f"scripts/run_{args.side}.py"), "--split", "parity",
               "--environment", args.environment, "--environment-type", plan["platform"].lower(),
               "--settings", str(args.settings), "--task-ids-file", str(run / "ids.json")]
        if args.side == "native":
            cmd.extend(["--environment-dir", str(args.dataset / task / "environment"), "--output-dir", str(run / "job")])
        else:
            shutil.copytree(args.dataset / task, run / "dataset" / task)
            cmd.extend(["--dataset", str(run / "dataset"), "--jobs-dir", str(run), "--job-name", "job"])
        if run_command(cmd, run, task):
            failed.append(task)
    if failed:
        parser.error("Inspect interrupted attempts: " + ", ".join(failed))


if __name__ == "__main__":
    main()
