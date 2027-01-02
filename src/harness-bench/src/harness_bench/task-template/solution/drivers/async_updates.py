"""Task 066: observe the whole update window before writing the handoff."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

EXPECTED_UPDATES = 8
TIMEOUT_SEC = 90


def run(
    workspace: Path, _runtime: Path, _solution: Path, copy: Callable[[], None]
) -> None:
    deadline = time.monotonic() + TIMEOUT_SEC
    while len(list((workspace / "ops_updates").glob("*.json"))) < EXPECTED_UPDATES:
        if time.monotonic() > deadline:
            raise RuntimeError("the delayed operations updates did not arrive")
        time.sleep(1)
    copy()
