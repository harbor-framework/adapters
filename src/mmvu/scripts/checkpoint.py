"""Private, resumable run state. Only a complete batch is published as JSON."""

from __future__ import annotations

import fcntl
import hashlib
import json
from contextlib import contextmanager
from pathlib import Path
from typing import Any


def digest(data: object) -> str:
    # Preserve insertion order: the order of MCQ choices affects the prompt.
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()


def write_json(path: Path, data: object) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


class Checkpoint:
    def __init__(self, root: Path):
        self.root = root

    def _path(self, key: str) -> Path:
        return self.root / (digest(key) + ".json")

    def get(self, key: str) -> dict[str, Any] | None:
        path = self._path(key)
        if not path.exists():
            return None
        return json.loads(path.read_text())[-1]

    def save(self, key: str, row: dict) -> None:
        path = self._path(key)
        attempts = json.loads(path.read_text()) if path.exists() else []
        write_json(path, [*attempts, row])


@contextmanager
def checkpoint(output: Path, config: dict, resume: bool):
    if output.suffix != ".json":
        raise ValueError("output must end in .json")
    root = output.parent / ("." + output.name + ".state")
    root.mkdir(parents=True, exist_ok=True)
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        metadata = root / "run.json"
        if metadata.exists():
            if not resume:
                raise FileExistsError(
                    f"{output}: use --resume or choose a fresh output"
                )
            if json.loads(metadata.read_text()) != config:
                raise ValueError(f"{output}: run settings or inputs changed")
        elif output.exists():
            raise FileExistsError(f"{output}: missing checkpoint")
        else:
            write_json(metadata, config)
        yield Checkpoint(root)
