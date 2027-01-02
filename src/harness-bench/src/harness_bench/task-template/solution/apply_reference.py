"""Apply the upstream reference for this task inside the agent container.

Most references are files. Some also change repository or service state; for
those the upstream ``setup_reference.py``, or a small driver that performs the
same steps through the public task interface, runs after the files are copied.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

SOLUTION = Path(__file__).resolve().parent
WORKSPACE = Path("/workspace")
RUNTIME = Path("/runtime")


def copy_reference() -> None:
    root = SOLUTION / "reference"
    for source in sorted(root.rglob("*")):
        if source.is_file():
            target = WORKSPACE / source.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


def load(path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def trusted_helper(command: list[str]) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        command,
        text=True,
        capture_output=True,
        check=False,
        env={
            **os.environ,
            "HB_WORKSPACE": str(WORKSPACE),
            "HB_RUNTIME": str(RUNTIME),
        },
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip() or completed.stdout.strip())
    return completed


def runtime_state(config: dict[str, Any]) -> dict[str, Any]:
    state: dict[str, Any] = {
        "REMOTE_PATH": str(RUNTIME / "remote.git"),
        "_RUN_TRUSTED_HELPER": trusted_helper,
    }
    for key, relative in config["state_files"].items():
        state[key] = json.loads((WORKSPACE / relative).read_text(encoding="utf-8"))
    return state


def main() -> None:
    config = json.loads((SOLUTION / "config.json").read_text(encoding="utf-8"))
    state = runtime_state(config)
    driver = SOLUTION / "driver.py"
    if driver.is_file():
        load(driver).run(WORKSPACE, RUNTIME, SOLUTION, copy_reference)
        return
    copy_reference()
    setup = SOLUTION / "setup_reference.py"
    if setup.is_file():
        load(setup).apply_reference(WORKSPACE, RUNTIME, state)


if __name__ == "__main__":
    main()
