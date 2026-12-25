"""Task 270: run the upstream solver through the published tool client."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any


def run(
    workspace: Path, _runtime: Path, solution: Path, _copy: Callable[[], None]
) -> None:
    spec = importlib.util.spec_from_file_location(
        "upstream_solve", solution / "data" / "solve.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load the upstream solver")
    upstream = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(upstream)
    client = workspace / "hb_tools" / "tool_client.py"

    def call_tool(_root: Path, tool: str, payload: dict[str, Any]) -> dict[str, Any]:
        completed = subprocess.run(
            [sys.executable, "-B", str(client), "--tool", tool],
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            capture_output=True,
            check=True,
        )
        return json.loads(completed.stdout)

    upstream.call_tool = call_tool
    print(json.dumps(upstream.solve(workspace), ensure_ascii=False))
