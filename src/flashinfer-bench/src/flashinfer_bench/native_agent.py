"""Harbor transport for upstream's KernelGenerator; no model prompts are rewritten."""

import os
import shlex
from typing import ClassVar

from harbor.agents.base import AgentCapabilities, BaseAgent


class FlashInferNativeAgent(BaseAgent):
    capabilities: ClassVar[AgentCapabilities] = AgentCapabilities(reasoning_effort=True)

    def __init__(
        self,
        *args,
        language="triton",
        rounds=10,
        attempts=2,
        reasoning_effort="high",
        seed=None,
        **kwargs,
    ):
        super().__init__(*args, reasoning_effort=reasoning_effort, **kwargs)
        self.settings = {
            "language": language,
            "rounds": rounds,
            "attempts": attempts,
            "reasoning-effort": reasoning_effort,
            "seed": seed,
        }

    @staticmethod
    def name():
        return "flashinfer-native"

    def version(self):
        return "15618a67e8d7b7f49ca61b5ba3b9f26a876d0bee"

    def _resolve_env(self, key: str) -> str | None:
        extra_env = self.extra_env
        if key in extra_env:
            return extra_env[key]
        return os.environ.get(key)

    async def setup(self, environment):
        pass  # Dependencies are installed by the task image.

    async def run(self, instruction, environment, context):
        if not self.model_name:
            raise ValueError("An explicit upstream model ID is required")
        api_key = self._resolve_env("LLM_API_KEY")
        if not api_key:
            raise ValueError("LLM_API_KEY must be set in agent env or environment")
        args = [
            "python",
            "/opt/adapter-runtime/generate.py",
            "--model",
            self.model_name,
        ]
        for name, value in self.settings.items():
            if value is not None:
                args.extend(["--" + name, str(value)])
        env = {"LLM_API_KEY": api_key}
        base_url = self._resolve_env("BASE_URL")
        if base_url:
            env["BASE_URL"] = base_url
        # Leave exec timeout unset so Harbor's trial-level timeout_multiplier governs execution.
        result = await environment.exec(
            shlex.join(args) + " > /logs/agent/native.log 2>&1",
            env=env,
        )
        context.metadata = {"upstream_revision": self.version(), **self.settings}
        if result.return_code != 0:
            raise RuntimeError(
                f"Native generator failed (exit {result.return_code}); "
                "see /logs/agent/native.log"
            )
