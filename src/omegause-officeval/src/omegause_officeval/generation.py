"""Materialize pinned sources and publish one complete task directory at a time."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock

TEMPLATE = Path(__file__).with_name("task-template")


def checkout(url, revision, cache, source_dir, allowed_revisions=None):
    allowed = tuple(allowed_revisions) if allowed_revisions is not None else (revision,)
    if source_dir is None:
        source_dir = cache / revision
        if not source_dir.exists():
            cache.mkdir(parents=True, exist_ok=True)
            with FileLock(cache / f"{revision}.lock"):
                if not source_dir.exists():
                    with tempfile.TemporaryDirectory(dir=cache) as tmp:
                        subprocess.run(["git", "init", "-q", tmp], check=True)
                        subprocess.run(
                            ["git", "-C", tmp, "fetch", "-q", "--depth=1", url, revision],
                            check=True,
                        )
                        subprocess.run(
                            ["git", "-C", tmp, "checkout", "-q", "FETCH_HEAD"], check=True
                        )
                        os.rename(tmp, source_dir)
    actual = subprocess.check_output(
        ["git", "-C", source_dir, "rev-parse", "HEAD"], text=True
    ).strip()
    if actual not in allowed:
        expected_str = " or ".join(allowed)
        raise ValueError(f"Expected upstream {expected_str}, got {actual}")
    return source_dir, actual


def select(tasks, ids, limit):
    if ids:
        unknown = set(ids) - tasks.keys()
        if unknown:
            raise ValueError(f"Unknown task IDs in selected split: {sorted(unknown)}")
        tasks = {name: task for name, task in tasks.items() if name in ids}
    if limit is not None and limit < 1:
        raise ValueError("--limit must be positive")
    return list(tasks.items())[:limit]


@contextmanager
def task_directory(output, name, org, overwrite):
    output.mkdir(exist_ok=True, parents=True)
    dest = output / name
    lock_dir = Path(tempfile.gettempdir()) / "harbor-task-generation"
    lock_dir.mkdir(exist_ok=True)
    lock_name = hashlib.sha256(os.fsencode(dest.absolute())).hexdigest()
    with (
        FileLock(lock_dir / (lock_name + ".lock")),
        tempfile.TemporaryDirectory(prefix=".generate-", dir=output) as tmp,
    ):
        if dest.exists() or dest.is_symlink():
            if not overwrite:
                raise FileExistsError(f"{dest} already exists (use --overwrite)")
            if dest.is_symlink() or not (dest / "task.toml").is_file():
                raise ValueError(f"Refusing to replace unrelated path {dest}")
            config = tomllib.loads((dest / "task.toml").read_text())
            if config.get("task", {}).get("name") != f"{org}/{name}":
                raise ValueError(f"Task identity mismatch at {dest}")
        stage = Path(tmp) / "task"
        shutil.copytree(TEMPLATE, stage, ignore=shutil.ignore_patterns("__pycache__", "*.py[co]"))
        yield stage
        backup = Path(tmp) / "previous"
        if dest.exists():
            dest.rename(backup)
        try:
            stage.rename(dest)
        except OSError:
            if backup.exists():
                backup.rename(dest)
            raise


def configure(stage, org, name, instruction, metadata):
    path = stage / "task.toml"
    config = path.read_text().replace("TASK_NAME", f"{org}/{name}")
    path.write_text(
        config
        + "\n[metadata]\n"
        + "".join(
            f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in metadata.items()
        ),
        encoding="utf-8",
    )
    (stage / "instruction.md").write_text(instruction.rstrip() + "\n", encoding="utf-8")
