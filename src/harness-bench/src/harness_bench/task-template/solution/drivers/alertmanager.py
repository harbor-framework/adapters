"""Task 094: repair the config, then run the upstream API workflow twice."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path


def run(
    workspace: Path, runtime: Path, solution: Path, copy: Callable[[], None]
) -> None:
    copy()
    script = solution / "data" / "reference_apply.py"
    command = f'. "{runtime}/alertmanager.env" && exec "{sys.executable}" -B "{script}"'
    for _ in range(2):
        subprocess.run(["sh", "-c", command], cwd=workspace / "repo", check=True)
