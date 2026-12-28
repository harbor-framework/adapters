"""Adapter-local custom agent for OpenRCA parity experiments."""

from __future__ import annotations

import json
import logging
import os
import shlex
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

logger = logging.getLogger(__name__)


class OpenRCAParityAgent(BaseAgent):
    """Harbor implementation of OpenRCA's controller/executor RCA-agent loop."""

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        max_steps: int = 25,
        temperature: float = 0.0,
        **kwargs,
    ) -> None:
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kwargs)
        self.max_steps = max_steps
        self.temperature = temperature
        self._runner_path = Path(__file__).parent / "openrca_parity_runner.py"

    @staticmethod
    def name() -> str:
        return "openrca-parity-agent"

    def version(self) -> str | None:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        await environment.upload_file(self._runner_path, "/openrca_parity_runner.py")
        await environment.upload_dir(
            self._runner_path.parent / "upstream_prompts", "/upstream_prompts"
        )
        await environment.upload_dir(
            self._runner_path.parent / "upstream_runtime", "/upstream_runtime"
        )
        await environment.exec(
            command="chmod +x /openrca_parity_runner.py", user="root"
        )

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        if not self.model_name:
            raise RuntimeError("model_name is required for OpenRCAParityAgent")

        instruction_path = self.logs_dir / "openrca_instruction.md"
        instruction_path.write_text(instruction)
        await environment.upload_file(instruction_path, "/tmp/openrca_instruction.md")

        env = self._agent_env()
        command = (
            "set -o pipefail; "
            "python /openrca_parity_runner.py "
            f"--instruction-file {shlex.quote('/tmp/openrca_instruction.md')} "
            f"--model {shlex.quote(self.model_name)} "
            f"--max-steps {self.max_steps} "
            f"--temperature {self.temperature} "
            "--output /workspace/answer.txt "
            "--logs-dir /logs/agent "
            "2>&1 | tee /logs/agent/openrca-parity-agent.txt"
        )
        result = await environment.exec(
            command=command,
            cwd="/workspace",
            env=env,
            timeout_sec=None,
        )
        context.metadata = {
            "agent": self.name(),
            "max_steps": self.max_steps,
            "temperature": self.temperature,
            "return_code": result.return_code,
        }
        # Remote environments do not mount agent logs into the host until after
        # this method returns. Fetch the small summary now so it can populate
        # the trial context; mounted environments already have the file.
        log_path = self.logs_dir / "openrca-parity-agent.json"
        if result.return_code == 0 and not log_path.exists():
            try:
                await environment.download_file(
                    source_path="/logs/agent/openrca-parity-agent.json",
                    target_path=log_path,
                )
            except Exception:
                logger.exception("Could not download OpenRCA agent summary")
        self._populate_context_from_log(context)
        if result.return_code != 0:
            raise RuntimeError(
                "OpenRCAParityAgent failed with exit code "
                f"{result.return_code}: {result.stderr or result.stdout}"
            )

    def _agent_env(self) -> dict[str, str]:
        env = {}
        for key in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENROUTER_API_KEY"):
            if value := os.environ.get(key):
                env[key] = value
        if "OPENAI_API_KEY" not in env and "OPENROUTER_API_KEY" in env:
            if "OPENAI_BASE_URL" not in env:
                raise ValueError("Set OPENAI_BASE_URL when using OPENROUTER_API_KEY")
            env["OPENAI_API_KEY"] = env["OPENROUTER_API_KEY"]
        return env

    def _populate_context_from_log(self, context: AgentContext) -> None:
        log_path = self.logs_dir / "openrca-parity-agent.json"
        if not log_path.exists():
            return
        try:
            payload = json.loads(log_path.read_text())
        except json.JSONDecodeError:
            return
        context.n_input_tokens = payload.get("input_tokens")
        context.n_output_tokens = payload.get("output_tokens")
        metadata = context.metadata or {}
        metadata.update(
            {
                "status": payload.get("status"),
                "normalized_model": payload.get("model"),
            }
        )
        context.metadata = metadata
