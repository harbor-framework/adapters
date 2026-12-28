"""Capture or compare OfficeVal scores for identical submitted artifact directories."""

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path


def manifest(folder):
    return {
        file.relative_to(folder).as_posix(): hashlib.sha256(file.read_bytes()).hexdigest()
        for file in sorted(folder.rglob("*"))
        if file.is_file()
    }


def renderer_version(backend):
    if backend == "linux":
        return subprocess.check_output(["soffice", "--version"], text=True).strip()
    if sys.platform != "win32":
        raise RuntimeError("Native layout replay requires Windows with Word installed")
    import win32com.client

    app = win32com.client.DispatchEx("Word.Application")
    try:
        return "Microsoft Word " + str(app.Version) + " build " + str(app.Build)
    finally:
        app.Quit()


def capture(options):
    results = {}
    renderer = None
    for submission in sorted(options.submissions.iterdir()):
        if not submission.is_dir():
            continue
        task = options.tasks / submission.name
        if not (task / "tests/grade.py").is_file():
            raise ValueError(f"No generated task for {submission.name}")
        metadata = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))["metadata"]
        if metadata["verifier_backend"] == "libreoffice-layout" and renderer is None:
            renderer = renderer_version(options.backend)
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            shutil.copytree(task / "environment/input", workspace / "input")
            shutil.copytree(submission, workspace / "output")
            logs = workspace / "logs"
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    task / "tests/grade.py",
                    "--backend",
                    options.backend,
                    "--output",
                    workspace / "output",
                    "--logs",
                    logs,
                ],
                check=True,
            )
            details = json.loads((logs / "details.json").read_text(encoding="utf-8"))
            results[task.name] = {
                "files": manifest(submission),
                "inputs": manifest(task / "environment/input"),
                "source_revision": metadata["source_revision"],
                "dataset_revision": metadata["dataset_revision"],
                "reward": float((logs / "reward.txt").read_text()),
                "gate": details["dim1_pass"],
                "rules": [[item["rule"], item["delta"]] for item in details.get("dim2_items", [])],
            }
    if not results:
        raise ValueError("No submission directories")
    report = {
        "backend": options.backend,
        "platform": platform.platform(),
        "renderer": renderer,
        "tasks": results,
    }
    options.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def compare(left_file, right_file):
    left, right = (
        json.loads(p.read_text(encoding="utf-8"))["tasks"] for p in (left_file, right_file)
    )
    if left.keys() != right.keys() or not left:
        raise ValueError("Task sets differ or are empty")
    differences = []
    for task, a in left.items():
        b = right[task]
        if any(
            a[key] != b[key] for key in ("files", "inputs", "source_revision", "dataset_revision")
        ):
            raise ValueError(f"Different files or benchmark revisions for {task}")
        if (a["reward"], a["gate"], a["rules"]) != (b["reward"], b["gate"], b["rules"]):
            differences.append(
                {
                    "task": task,
                    "left_reward": a["reward"],
                    "right_reward": b["reward"],
                    "left_gate": a["gate"],
                    "right_gate": b["gate"],
                    "left_rules_only": [r for r in a["rules"] if r not in b["rules"]],
                    "right_rules_only": [r for r in b["rules"] if r not in a["rules"]],
                }
            )
    print(
        json.dumps(
            {
                "tasks": len(left),
                "matching": len(left) - len(differences),
                "differences": differences,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("capture")
    run.add_argument("--tasks", required=True, type=Path)
    run.add_argument("--submissions", required=True, type=Path)
    run.add_argument("--backend", required=True, choices=("linux", "native"))
    run.add_argument("--report", required=True, type=Path)
    diff = commands.add_parser("compare")
    diff.add_argument("left", type=Path)
    diff.add_argument("right", type=Path)
    args = parser.parse_args()
    if args.command == "capture":
        capture(args)
    else:
        compare(args.left, args.right)
