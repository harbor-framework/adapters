"""Render instructions and pinned service addresses."""

from __future__ import annotations

import hashlib
from typing import Any

from harness_bench.catalog import UpstreamTask

SERVICE_HOST = "controller"
SERVICE_PORT = 8080


def service_pin(task: UpstreamTask, source_commit: str) -> dict[str, Any]:
    """Derive the capability that replaces the per-run random URL segment."""
    seed = f"{source_commit}:{task.harbor_id}".encode()
    return {
        "port": SERVICE_PORT,
        "capability": hashlib.sha256(seed).hexdigest()[:48],
    }


def rendered_state(task: UpstreamTask, pin: dict[str, Any]) -> dict[str, str]:
    """Return the string values that the upstream hook publishes to the prompt."""
    hooks = task.read_hooks()
    base = f"http://{SERVICE_HOST}:{pin['port']}"
    if '"MOCK_SITE_BASE"' in hooks:
        return {"MOCK_SITE_BASE": f"{base}/appointment/{pin['capability']}"}
    if '"ALERTMANAGER_URL"' in hooks:
        return {
            "ALERTMANAGER_URL": f"{base}/alertmanager/{pin['capability']}",
            "ALERTMANAGER_ENV": "/runtime/alertmanager.env",
        }
    if "GOLD20_TOOL_URL" in hooks:
        return {"GOLD20_TOOL_URL": f"{base}/gold20/{pin['capability']}"}
    return {}


def _normalize_paths(values: object) -> list[str]:
    paths: list[str] = []
    for item in values if isinstance(values, list) else []:
        original = str(item).strip().replace("\\", "/")
        path = original.rstrip("/") + ("/" if original.endswith("/") else "")
        if path not in paths:
            paths.append(path)
    return paths


def render_instruction(task: UpstreamTask, state: dict[str, str]) -> str:
    """Reproduce ``render_prompt`` of the upstream runner byte for byte."""
    text = task.instruction.replace("$WORKSPACE", "/workspace")
    for key, value in state.items():
        text = text.replace(f"${key}", value)
    contract = task.metadata["mutation_contract"]

    def paths(field: str) -> str:
        values = _normalize_paths(contract.get(field))
        return ", ".join(f"`{path}`" for path in values) if values else "none"

    return (
        text.rstrip()
        + "\n\n---\n\n"
        + "## Enforced workspace change contract\n\n"
        + "The controller compares the final state of `/workspace` after "
        + "every round with that round's starting state. At the end of the "
        + "round, only these final-state differences may remain:\n\n"
        + f"- Create: {paths('allowed_created')}\n"
        + f"- Modify: {paths('allowed_modified')}\n"
        + f"- Delete: {paths('allowed_deleted')}\n\n"
        + "Do not leave any other created, modified, or deleted path in "
        + "`/workspace`; do not leave symlinks, special files, or "
        + "undeclared directories there. Put persistent scratch helpers in "
        + "`/runtime` and single-round temporary files in `/tmp`.\n"
    )
