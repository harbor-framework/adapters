"""
Harbor agent for Petri parity. The target is the raw model, as in upstream Petri.

Installs the auditor image's pinned dependencies in the task container and runs `target_runner.py`.
"""

import os
import shlex
import tempfile
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from .adapter import INSPECT_AI_VERSION, REQUIREMENTS_LOCK

AGENT_VERSION = "1.0.0"
REQUIREMENTS_PATH = "/installed-agent/requirements.lock"
RUNNER_SOURCE = Path(__file__).with_name("target_runner.py")
RUNNER_PATH = "/installed-agent/target_runner.py"
FORWARDED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "OPENAI_API_KEY", "OPENAI_BASE_URL")


class PetriTargetAgent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "petri-target"

    def version(self) -> str:
        return f"{AGENT_VERSION}+inspect_ai-{INSPECT_AI_VERSION}"

    async def setup(self, environment: BaseEnvironment) -> None:
        lock = "".join(line for line in REQUIREMENTS_LOCK.read_text().splitlines(keepends=True) if not line.startswith("inspect-petri"))
        await environment.exec("mkdir -p /installed-agent")

        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "requirements.lock"
            lock_path.write_text(lock)
            await environment.upload_file(lock_path, REQUIREMENTS_PATH)

        await environment.upload_file(RUNNER_SOURCE, RUNNER_PATH)

        result = await environment.exec(f"pip install --no-cache-dir --quiet -r {REQUIREMENTS_PATH}", timeout_sec=900)
        if result.return_code != 0:
            raise RuntimeError(f"Failed to install the Petri target runner: {result.stderr or result.stdout}")

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        if not self.model_name:
            raise ValueError("PetriTargetAgent requires a model (-m provider/model)")

        env = {k: v for k in FORWARDED_ENV if (v := os.environ.get(k))}
        env.update(self._extra_env)

        result = await environment.exec(
            f"python3 {RUNNER_PATH} --model {shlex.quote(self.model_name)} > /logs/agent/target_runner.log 2>&1; "
            "rc=$?; tail -n 50 /logs/agent/target_runner.log; exit $rc",
            env=env,
        )

        if result.return_code != 0:
            raise RuntimeError(f"Petri target runner failed: {result.stdout or result.stderr}")
