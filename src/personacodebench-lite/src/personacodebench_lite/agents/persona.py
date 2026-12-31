"""Harbor agent for PersonaCodeBench tasks.

Runs upstream's coding agent, simulated user and online judge on the host
against the trial's container. The task's profile selects the upstream scaffold.
Requires Harbor's Docker environment, because upstream uses ``docker`` commands.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import tomllib
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.environments.docker.docker import DockerEnvironment
from harbor.models.agent.context import AgentContext

from ..adapter import SUPPORTED_PROFILES
from ..roles import simulator_config

AGENT_KEY_ENV = "PERSONACODEBENCH_AGENT_API_KEY"


class PersonaAgent(BaseAgent):
    def __init__(
        self,
        *args,
        base_url: str | None = None,
        api: str = "chat_completions",
        reasoning_effort: str | None = None,
        max_tokens_field: str = "max_completion_tokens",
        request_timeout_sec: float = 300,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._base_url = base_url
        self._api = api
        self._reasoning_effort = reasoning_effort
        self._max_tokens_field = max_tokens_field
        self._request_timeout_sec = float(request_timeout_sec)

    @staticmethod
    def name() -> str:
        return "persona-agent"

    def version(self) -> str | None:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        if not isinstance(environment, DockerEnvironment):
            raise RuntimeError("persona-agent needs Harbor's docker environment")

    def _config(self) -> dict:
        if self._parsed_model_name is None:
            raise RuntimeError("persona-agent needs a model, for example -m openai/...")
        base_url = (
            self._base_url
            or self._get_env("PCB_AGENT_BASE_URL", "OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        )
        agent = {
            "api": self._api,
            "base_url": base_url,
            "model": self._parsed_model_name,
            "api_key_env": AGENT_KEY_ENV,
            "max_tokens_field": self._max_tokens_field,
            "timeout_sec": self._request_timeout_sec,
        }
        if self._reasoning_effort:
            agent["request_options"] = {"reasoning_effort": self._reasoning_effort}
        return {"agent": agent, "user_simulator": simulator_config()}

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        task_dir = Path(environment.environment_dir).parent
        metadata = tomllib.loads((task_dir / "task.toml").read_text())["metadata"]
        if metadata["profile"] not in SUPPORTED_PROFILES:
            raise RuntimeError(f"persona-agent cannot run {metadata['profile']} tasks")
        key = self._get_env(AGENT_KEY_ENV, "OPENAI_API_KEY")
        if not key:
            raise RuntimeError(f"set {AGENT_KEY_ENV} or OPENAI_API_KEY")

        # logs_dir is mounted in the container. Hidden requirements and judge
        # prompts must stay outside it while the coding agent is running.
        private = self.logs_dir.with_name("persona-controller").resolve()
        private.mkdir(parents=True)
        config = private / "api.json"
        config.write_text(json.dumps(self._config(), indent=2))
        container = await self._container_id(environment)
        initial = await self._process_ids(environment)

        process = await asyncio.create_subprocess_exec(
            *(sys.executable, "-m", "personacodebench_lite.agents.bounded"),
            *("--seconds", str(metadata["interaction_timeout_sec"])),
            *("--output", str(private), "--"),
            *(sys.executable, "-B", "-m", "personacodebench_lite.agents.worker"),
            *("--row", str((task_dir / "tests" / "persona" / "row.json").resolve())),
            *("--config", str(config)),
            *("--output", str(private)),
            *("--container", container),
            env={**os.environ, **self.extra_env, AGENT_KEY_ENV: key},
        )
        try:
            await process.wait()
        except asyncio.CancelledError:
            process.send_signal(signal.SIGTERM)
            await process.wait()
            raise
        finally:
            self._record_usage(private, context)

        session_path = private / "session.json"
        if process.returncode or not session_path.is_file():
            raise RuntimeError(
                f"the persona episode did not finish; see {private / 'worker.log'}"
            )
        session = json.loads(session_path.read_text())
        limit = json.loads((private / "time-limit.json").read_text())
        if limit["timed_out"] and limit["timeout_phase"] == "interaction":
            session["interaction_failure"] = "total_timeout"
        # Upstream grades a snapshot, which has no running processes. Stop what
        # the coding agent left behind before writing the record it could edit.
        # The container's own first processes must survive for the verifier.
        started = await self._process_ids(environment) - initial
        if started:
            await environment.exec(
                f"kill -9 {' '.join(sorted(started))} 2>/dev/null || true", user="root"
            )
        await environment.exec("mkdir -p /logs/artifacts", user="root")
        patch = session.pop("patch", None)
        if patch is not None:
            (private / "model.patch").write_text(patch, encoding="utf-8", newline="\n")
            await environment.upload_file(
                private / "model.patch", "/logs/artifacts/model.patch"
            )
        session_path.write_text(json.dumps(session, ensure_ascii=False, indent=2))
        await environment.upload_file(session_path, "/logs/artifacts/pcb-session.json")
        context.metadata = {
            "agent": self.name(),
            "simulator_model": simulator_config()["model"],
            "episode_valid": session["episode_valid"],
            "interaction_failure": session["interaction_failure"],
            "requirements_disclosed": len(session["disclosed"]),
        }

    @staticmethod
    async def _process_ids(environment: BaseEnvironment) -> set[str]:
        result = await environment.exec("ls /proc", user="root")
        return {name for name in (result.stdout or "").split() if name.isdigit()}

    @staticmethod
    async def _container_id(environment: DockerEnvironment) -> str:
        result = await environment._run_docker_compose_command(["ps", "-q", "main"])
        ids = (result.stdout or "").split()
        if len(ids) != 1:
            raise RuntimeError(f"expected one main container, found {len(ids)}")
        return ids[0]

    @staticmethod
    def _record_usage(private: Path, context: AgentContext) -> None:
        records = [
            json.loads(line)
            for calls in private.rglob("api-calls.jsonl")
            for line in calls.read_text().splitlines()
        ]
        own = [record for record in records if record["role"] == "agent"]
        context.n_input_tokens = sum(r["input_tokens"] or 0 for r in own)
        context.n_output_tokens = sum(r["output_tokens"] or 0 for r in own)
