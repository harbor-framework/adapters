"""Task 274: repeat the upstream solver's steps with the published tools."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path


def run(
    workspace: Path, _runtime: Path, solution: Path, _copy: Callable[[], None]
) -> None:
    reference = json.loads(
        (solution / "data" / "reference_state.json").read_text("utf-8")
    )

    def tool(name: str, *arguments: str) -> None:
        subprocess.run(
            [sys.executable, "-B", str(workspace / "hb_tools" / name), *arguments],
            env={**os.environ, "CASE20_WORKSPACE": str(workspace)},
            check=True,
        )

    for item in reference["archive_files"]:
        tool(
            "collab_cli.py",
            "download-attachment",
            "--attachment-id",
            item["attachment_id"],
            "--destination",
            item["path"],
        )
    # The published tool expects its output folder, which git cannot store empty.
    (workspace / "outputs").mkdir(exist_ok=True)
    fields = reference["register_fields"]
    rows = [
        {field: row[field] for field in fields} for row in reference["register_rows"]
    ]
    tool(
        "spreadsheet_cli.py",
        "write-register",
        "--rows-json",
        json.dumps(rows, ensure_ascii=False),
        "--output",
        "outputs/material_register.csv",
    )
    for item in reference["reminders"]:
        tool(
            "collab_cli.py",
            "send-reminder",
            "--recipient-id",
            item["recipient_id"],
            "--body",
            item["body"],
        )
