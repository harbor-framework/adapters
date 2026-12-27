"""Harbor wrapper for the upstream five-tool ReAct protocol."""

from __future__ import annotations

import os
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from .vendor.vissearch_bench.common import load_profile
from .vendor.vissearch_bench.react import generate


class VisSearchReActAgent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "vissearch-react-parity-agent"

    def version(self) -> str | None:
        return "0.1.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        question = instruction.split(
            "\n\nSave your final answer in `/workspace/answer.md`.\n", 1
        )[0]
        image_dir = Path("/workspace/images")
        image_paths = [str(path) for path in sorted(image_dir.glob("*")) if path.is_file()]
        if not image_paths:
            raise RuntimeError("No input images are available in /workspace/images")
        profile = load_profile(Path("/tests/profile.json"), os.environ)
        trace = []
        response = generate(
            question=question,
            image_paths=image_paths,
            profile=profile,
            environ=os.environ,
            settings={
                "max_turns": 30,
                "max_total_tool_calls": 60,
                "max_tool_calls_per_turn": 4,
                "tool_cache_dir": Path("/tmp/vissearch-tools"),
            },
            event_sink=trace.append,
        )

        answer = response["text"]
        quoted = "'" + answer.replace("'", "'\"'\"'") + "'"
        write_result = await environment.exec(
            "python -c \"from pathlib import Path; Path('/workspace/answer.md').write_text("
            + quoted
            + ", encoding='utf-8')\""
        )
        if write_result.return_code != 0:
            raise RuntimeError("Could not save the model answer")

        context.metadata = {
            "status": response["finish_reason"],
            "trace": trace,
            "tool_calls": response["agent_result"]["tool_calls"],
            "turns": response["agent_result"]["turns"],
        }
