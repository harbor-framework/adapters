"""Task 269: run the upstream solver against the public tool endpoint."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path


def run(
    _workspace: Path, runtime: Path, solution: Path, _copy: Callable[[], None]
) -> None:
    endpoint = json.loads((runtime / "gold20-service.json").read_text("utf-8"))
    data = solution / "data"
    command = [
        sys.executable,
        "-B",
        str(data / "solve.py"),
        "--base-url",
        endpoint["url"],
        "--constraints",
        str(data / "task_constraints.json"),
    ]
    subprocess.run(command, check=True)
