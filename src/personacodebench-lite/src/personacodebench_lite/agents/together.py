"""Run upstream's SWE-Together episode in a container Harbor started.

The controller, simulated user, online judge and coding agent are upstream's
code. The episode uses the trial's container instead of starting its own, and
final grading is left to the Harbor verifier.
"""

from __future__ import annotations

import asyncio
import copy
import json
import subprocess
import sys
from pathlib import Path

from harbor.environments.docker import docker as harbor_docker

from ..adapter import SESSION_VERSION


class GradingDeferred(Exception):
    """Ends the upstream episode at the point where final grading starts."""


def adopted_environment(container: str) -> type:
    collect_output = harbor_docker.DockerEnvironment._collect_buffered_output

    class AdoptedEnvironment:
        """The part of Harbor's DockerEnvironment that the episode uses."""

        def __init__(self, **kwargs) -> None:
            pass

        async def start(self, force_build: bool) -> None:
            pass

        async def stop(self, delete: bool) -> None:
            pass  # Harbor removes the container after the verifier has run.

        async def exec(self, command: str, cwd: str, timeout_sec: int):
            process = await asyncio.create_subprocess_exec(
                *("docker", "exec", "-w", cwd, container, "bash", "-c", command),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            return await collect_output(process, timeout_sec=timeout_sec)

        async def upload_dir(self, source_dir: Path, target_dir: str) -> None:
            process = await asyncio.create_subprocess_exec(
                *("docker", "cp", str(source_dir), f"{container}:{target_dir}")
            )
            if await process.wait():
                raise RuntimeError(f"could not copy {source_dir} to the container")

    return AdoptedEnvironment


def run_together(
    root: Path, row: dict, config: dict, out: Path, container: str
) -> dict:
    sys.path.insert(0, str(root))
    from swe_together_pilot.persona_runtime import public_run

    captured: dict = {}

    class DeferringSimulator(public_run.UserSimulator):
        async def finish(self, evidence):
            captured.update(simulator=self, evidence=evidence)
            raise GradingDeferred

    public_run.UserSimulator = DeferringSimulator
    # The episode imports this name when it starts.
    harbor_docker.DockerEnvironment = adopted_environment(container)

    workdir = row["environment"]["agent"]["workdir"]
    base_commit = subprocess.check_output(
        ["docker", "exec", "-w", workdir, container]
        + ["git", "-c", f"safe.directory={workdir}", "rev-parse", "HEAD"],
        text=True,
    ).strip()
    task = root / "tasks" / row["source"]["task_id"]
    binding = json.loads((task / "tests" / "persona" / "binding.json").read_text())
    result = asyncio.run(
        public_run.episode(
            binding,
            task,
            config,
            out / "episode",
            row["environment"]["agent"]["image"],
            seconds=row["budget"]["episode_timeout_sec"],
            max_steps=json.loads(row["interaction"]["config_json"])["max_agent_steps"],
        )
    )
    if not captured:
        raise RuntimeError(f"the episode ended before grading: {result.get('error')}")
    return session_record(row, binding, result, base_commit, **captured)


def session_record(
    row: dict, binding: dict, result: dict, base_commit: str, simulator, evidence: dict
) -> dict:
    undisclosed = [
        requirement["id"]
        for requirement in binding["persona"]["bound_evolved_requirements"]
        if requirement["id"] not in simulator.disclosed
    ]
    early_stop = next(
        (
            flag
            for flag in (
                "api_interrupted",
                "online_judge_unavailable",
                "interaction_stalled",
            )
            if result.get(flag)
        ),
        None,
    )
    progress = any(
        message["role"] == "agent" and message["text"].strip()
        for message in simulator.history
    ) or any(
        item["text"].strip() not in ("", "(no changes)")
        for item in evidence["artifacts"]
    )
    return {
        "version": SESSION_VERSION,
        "content_sha256": row["content_sha256"],
        "episode_valid": not simulator.invalid and not undisclosed,
        "invalid_reasons": list(simulator.invalid),
        "interaction_failure": None,
        "api_interruption": early_stop
        and {
            "reason": early_stop,
            "artifacts_available": True,
            "agent_progress": progress,
            "integrity": not simulator.invalid,
        },
        "disclosed": simulator.disclosed,
        "command_records": [
            {k: v for k, v in item.items() if k != "matches_current_snapshot"}
            for item in evidence["execution_history"]
        ],
        "transcript": copy.deepcopy(simulator.history),
        "simulator": {
            "native_disclosed": simulator.native_disclosed,
            "user_accepted": simulator.user_accepted,
            "accepted_revision": simulator._gate_met_evidence_revision,
            "verdicts": simulator.verdicts,
            "base_commit": base_commit,
        },
    }
