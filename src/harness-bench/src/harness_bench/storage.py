"""Atomic task directories and a checksummed dataset manifest."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

MANIFEST_NAME = "manifest.json"
LOCK_NAME = ".lock"
_STAGING_PREFIX = ".harness-bench-"


class DatasetError(RuntimeError):
    """The output directory cannot be updated safely."""


def file_checksums(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def write_json_atomic(path: Path, value: object) -> None:
    temporary = path.with_name(f"{_STAGING_PREFIX}{path.name}-{uuid.uuid4().hex}")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _lock(stream: IO[bytes]) -> None:
    """Take an exclusive lock that ends with the process, however it ends."""
    if sys.platform == "win32":
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)


class Dataset:
    """One output directory that only ever contains complete tasks."""

    def __init__(self, root: Path, identity: dict[str, Any]) -> None:
        self.root = root
        self.identity = identity
        self.tasks: dict[str, dict[str, Any]] = {}

    @contextmanager
    def locked(self) -> Generator[None]:
        """Keep other writers out. They would remove the staging directories."""
        self.root.mkdir(parents=True, exist_ok=True)
        # The empty file stays: removing it would let two writers lock two files.
        with (self.root / LOCK_NAME).open("ab") as stream:
            try:
                _lock(stream)
            except (BlockingIOError, PermissionError) as exc:
                raise DatasetError(
                    f"another process is writing to {self.root}; wait for it to end"
                ) from exc
            yield

    def open(self, selected: set[str], *, overwrite: bool) -> None:
        """Load an existing dataset and refuse to mix it with another one."""
        for stale in self.root.glob(f"{_STAGING_PREFIX}*"):
            self._recover(stale)
        path = self.root / MANIFEST_NAME
        existing = {
            child.name
            for child in self.root.iterdir()
            if child.is_dir() and not child.name.startswith(".")
        }
        if not path.is_file():
            if existing:
                raise DatasetError(
                    f"{self.root} contains directories without a manifest: "
                    f"{sorted(existing)[:5]}; use an empty output directory"
                )
            # Record ownership first, so an interrupted run can be resumed.
            self.save()
            return
        manifest = json.loads(path.read_text(encoding="utf-8"))
        self.tasks = {
            name: record
            for name, record in manifest["tasks"].items()
            if name in existing
        }
        foreign = sorted((existing | set(self.tasks)) - selected)
        if foreign:
            raise DatasetError(
                f"{self.root} already holds tasks outside this selection: "
                f"{foreign[:5]}; use another output directory for another subset"
            )
        if manifest["identity"] != self.identity:
            if not overwrite:
                raise DatasetError(
                    f"{self.root} was generated from another source or with other "
                    "options; pass --overwrite to regenerate the whole selection"
                )
            # The first save records the new identity. Forget the old tasks, so
            # that a resumed run cannot mistake them for tasks of that identity.
            self.tasks = {}

    def _recover(self, path: Path) -> None:
        """Finish or roll back a replacement that was interrupted."""
        if path.is_dir() and path.name.startswith(f"{_STAGING_PREFIX}backup-"):
            target = self.root / path.name.split("--", 1)[1]
            if not target.exists():
                path.rename(target)
                return
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()

    def is_complete(self, name: str) -> bool:
        """Return whether a task can be kept; reject local modifications."""
        record = self.tasks.get(name)
        if record is None:
            return False
        if file_checksums(self.root / name) != record["files"]:
            raise DatasetError(
                f"{self.root / name} differs from the manifest; "
                "pass --overwrite to regenerate it"
            )
        return True

    def replace(
        self, name: str, build: Callable[[Path], None], record: dict[str, Any]
    ) -> None:
        """Build a task aside, then swap it in. A failure keeps the old task."""
        token = uuid.uuid4().hex
        staging = self.root / f"{_STAGING_PREFIX}new-{token}--{name}"
        backup = self.root / f"{_STAGING_PREFIX}backup-{token}--{name}"
        target = self.root / name
        try:
            staging.mkdir()
            build(staging)
            files = file_checksums(staging)
            if target.exists():
                target.rename(backup)
            try:
                staging.rename(target)
            except OSError:
                if backup.exists():
                    backup.rename(target)
                raise
        finally:
            if staging.exists():
                shutil.rmtree(staging)
        self.tasks[name] = {**record, "files": files}
        self.save()
        if backup.exists():
            shutil.rmtree(backup)

    def save(self) -> None:
        write_json_atomic(
            self.root / MANIFEST_NAME,
            {
                "schema_version": 1,
                "identity": self.identity,
                "tasks": self.tasks,
            },
        )
