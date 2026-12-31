"""Run upstream's Terminal-Bench 3 episode in a container Harbor started.

The terminal agent, simulated user and online judge are upstream's. Collecting
the files and grading them are left to Harbor and its verifier.
"""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

from harbor.environments.docker.docker import DockerEnvironment
from harbor.models.agent.context import AgentContext
from personacodebench import worker

from ..adapter import SESSION_VERSION

# Upstream scores these endings as failures.
_FAILED = ("turn_limit", "user_abandoned", "agent_action_limit")
_INTERRUPTED = ("api_interrupted", "online_judge_unavailable")


class AdoptedEnvironment:
    """The part of Harbor's DockerEnvironment that the agent uses."""

    def __init__(self, container: str) -> None:
        self.container = container

    async def exec(self, command: str, timeout_sec: float):
        process = await asyncio.create_subprocess_exec(
            *("docker", "exec", self.container, "bash", "-c", command),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        return await DockerEnvironment._collect_buffered_output(
            process, timeout_sec=timeout_sec
        )

    async def download_file(self, source_path: str, target_path: Path) -> None:
        process = await asyncio.create_subprocess_exec(
            *("docker", "cp", f"{self.container}:{source_path}", str(target_path)),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, error = await process.communicate()
        if process.returncode:
            raise RuntimeError(error.decode(errors="replace")[-1000:])


def run_terminal(
    root: Path, row: dict, config: dict, out: Path, container: str
) -> dict:
    worker.install_tb3(root, config, out)
    from protocol import visible_transcript
    from terminal_agent import PersonaTerminalAgent

    binding = root / "tasks" / row["source"]["task_id"] / "tests/persona/binding.json"
    agent = PersonaTerminalAgent(
        logs_dir=out / "agent",
        model_name=config["agent"]["model"],
        arm="persona",
        limit_seconds=row["budget"]["episode_timeout_sec"],
        binding_path=str(binding),
    )
    environment = AdoptedEnvironment(container)
    agent.environment = environment
    agent.ids = {"main": container}
    try:
        asyncio.run(agent.run("", environment, AgentContext()))
    finally:
        # Upstream leaves the container paused, but Harbor still needs it.
        subprocess.run(
            ["docker", "unpause", container], capture_output=True, check=False
        )
    return session_record(row, agent, visible_transcript(agent.events))


def session_record(row: dict, agent, transcript: list[dict]) -> dict:
    terminal = agent.terminal
    failure = None
    if agent.expired:
        failure = "total_timeout"
    elif terminal in _FAILED:
        failure = terminal
    invalid = []
    if terminal == "ready":
        if not agent.requirement_loop.snapshot()["perceived_complete"]:
            invalid.append("unresolved_requirement_reviews")
    elif not failure and terminal not in _INTERRUPTED:
        invalid.append(terminal)
    progress = any(
        (event["kind"] == "shell_result" and "error" not in event["data"])
        or (
            event["kind"] == "agent_action" and event["data"].get("message", "").strip()
        )
        for event in agent.events
    )
    return {
        "version": SESSION_VERSION,
        "content_sha256": row["content_sha256"],
        "episode_valid": not invalid,
        "invalid_reasons": invalid,
        "interaction_failure": failure,
        "api_interruption": {
            "reason": terminal,
            "artifacts_available": True,
            "agent_progress": progress,
            "integrity": True,
        }
        if terminal in _INTERRUPTED
        else None,
        "disclosed": {
            item["requirement_id"]: item["turn"]
            for item in agent.persona_evidence
            if item["requirement_id"]
        },
        "command_records": [],
        "transcript": transcript,
    }
