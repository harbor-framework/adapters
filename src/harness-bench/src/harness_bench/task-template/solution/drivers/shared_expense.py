"""Task 271: run the upstream solver through the published tool client."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from argparse import Namespace
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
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

    def call(*arguments: str) -> Any:
        completed = subprocess.run(
            [sys.executable, "-B", str(client), *arguments],
            text=True,
            capture_output=True,
            check=True,
        )
        return json.loads(completed.stdout)

    def create_request(arguments: Namespace) -> Any:
        return call(
            "create-payment-request",
            "--participant-id",
            arguments.participant_id,
            "--recipient-account-id",
            arguments.recipient_account_id,
            "--amount-fen",
            str(arguments.amount_fen),
            "--note",
            arguments.note,
        )

    tools = SimpleNamespace(
        read_expense=lambda _workspace: unwrap(call("read-expense"), "expense"),
        list_contacts=lambda _workspace: unwrap(call("list-contacts"), "contacts"),
        create_request=create_request,
        write_report=lambda arguments: call(
            "write-status-report", "--content-json", arguments.content_json
        ),
    )
    upstream.load_tools = lambda _path: tools
    print(json.dumps(upstream.solve(workspace, client), ensure_ascii=False))


def unwrap(value: Any, key: str) -> Any:
    return value[key] if isinstance(value, dict) and key in value else value
