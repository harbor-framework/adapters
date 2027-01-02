"""Stage one submission and compute the upstream mutation report.

Runs as root inside the *original* upstream grader image, with the complete
upstream checkout mounted read-only at ``/upstream``. It imports the real
``tools/run_benchmark.py``. It deliberately shares no code with the generated
Harbor verifier, so the comparison is between two independent paths.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, "/upstream/tools")
import run_benchmark as upstream

TARGET = Path("/stage")


def follow_file_identity(root: Path, staged: Path, identity: dict) -> None:
    """Point recorded inode numbers at the staged copies of the same files.

    Upstream mounts one directory into the agent and the grader container, so a
    recorded inode stays valid. A copied workspace has new inodes. Only JSON
    records that match a captured identity exactly are translated.
    """
    current = {
        tuple(old): (staged / name).stat()
        for name, old in identity.items()
        if (staged / name).is_file()
    }
    for path in root.rglob("*.json"):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            record = json.loads(path.read_text("utf-8"))
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        new = current.get((record.get("device"), record.get("inode")))
        if new is not None:
            record |= {"device": new.st_dev, "inode": new.st_ino}
            path.write_text(json.dumps(record) + "\n", "utf-8")


def main() -> None:
    task_dir = Path("/upstream") / sys.argv[1]
    metadata = upstream.yaml.safe_load((task_dir / "task.yaml").read_text("utf-8"))
    raw = TARGET / "raw"
    with tarfile.open("/submission.tar.gz") as archive:
        archive.extractall(raw, filter="fully_trusted")
    capture = json.loads((raw / "control/capture.json").read_text("utf-8"))
    for name in ("workspace", "runtime"):
        target = TARGET / name
        target.mkdir(parents=True)
        if (raw / name).is_dir():
            # Unlike copytree, this keeps the special files an agent may leave.
            for child in (raw / name).iterdir():
                shutil.move(child, target / child.name)

    baseline_archive = raw / "control/baseline.tar"
    before_root = Path("/tmp/before")
    if baseline_archive.is_file():
        with tarfile.open(baseline_archive) as archive:
            archive.extractall(before_root, filter="fully_trusted")
        before_workspace = before_root / "workspace"
    else:
        before_workspace = before_root / "workspace"
        task = upstream.BenchmarkTask(task_dir.name, "", "", "", task_dir, metadata, "")
        upstream.stage_workspace_seed(task, before_workspace)
    identity = capture.get("file_identity") or {}
    for root in (TARGET / "workspace", before_workspace):
        follow_file_identity(root, TARGET / "workspace", identity)
    before = upstream.workspace_manifest(before_workspace)
    final = upstream.workspace_manifest(TARGET / "workspace")
    after = {
        path: entry
        for path, entry in final.items()
        if path not in capture["post_round_environment_mutations"]["created"]
    }
    contract = metadata["mutation_contract"]
    report = upstream.measure_agent_workspace_mutation(
        before,
        after,
        contract=contract,
        trusted=capture["environment_mutations"],
        protected_paths=set(before),
    )
    aggregate = upstream.aggregate_workspace_mutations([report], contract=contract)
    aggregate["final_workspace_sha256"] = upstream.manifest_sha256(final)
    aggregate["final_workspace_entry_count"] = len(final)
    control = TARGET / "control"
    control.mkdir()
    upstream.atomic_json(control / "workspace-mutation.json", aggregate)
    for name in ("workspace", "runtime", "control"):
        root = TARGET / name
        upstream.make_readable(root)
        for path in [root, *root.rglob("*")]:
            os.chown(path, 1000, 1000, follow_symlinks=False)


if __name__ == "__main__":
    main()
