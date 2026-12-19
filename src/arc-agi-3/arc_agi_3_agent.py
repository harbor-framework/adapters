"""
Harbor agent for ARC-AGI-3 that runs the upstream BenchmarkingAgent from arc-agi-3-benchmarking.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shlex
from typing import Any

import numpy as np
from arc_agi import EnvironmentWrapper
from arc_agi.models import EnvironmentInfo
from arc_agi_3.adapter import load_game_metadata
from arcengine import ActionInput, FrameDataRaw, GameAction, GameState
from benchmarking.agent import BenchmarkingAgent
from benchmarking.base import ExitReason
from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

logger = logging.getLogger(__name__)

PLAY = "/workspace/play.py"
EXEC_TIMEOUT_SEC = 300
UPSTREAM_COMMIT = "7b168692d72a61629a8c7d89ed89dc08b5b0ade0"


class ActionBudgetReached(RuntimeError):
    """
    Runtime error when the sidecar refused an action
    because the level's action budget is spent.
    """


async def _play(environment: BaseEnvironment, args: tuple[str, ...]) -> dict[str, Any]:
    """Run one play.py instance in the task container and return its JSON."""
    command = " ".join(["python3", PLAY, *map(shlex.quote, args)])
    stdout = (await environment.exec(command=command, timeout_sec=EXEC_TIMEOUT_SEC)).stdout
    payload = json.loads(stdout[stdout.find("{") : stdout.rfind("}") + 1])

    if payload.get("error_code") == "action_budget_reached":
        raise ActionBudgetReached(payload["error"])

    if "error" in payload:
        raise RuntimeError(f"`{command}` failed: {payload["error"]}")

    return payload


def _to_raw(payload: dict[str, Any]) -> FrameDataRaw:
    """Build the FrameDataRaw out of a frame."""
    raw = FrameDataRaw()
    raw.game_id = payload["game_id"]
    raw.guid = payload["guid"]
    raw.frame = [np.array(f, dtype=np.int8) for f in payload["frame"]]
    raw.state = GameState(payload["state"])
    raw.levels_completed = payload["levels_completed"]
    raw.win_levels = payload["win_levels"]
    raw.available_actions = payload["available_actions"]
    raw.full_reset = payload["full_reset"]

    return raw


class HarborEnvironmentWrapper(EnvironmentWrapper):
    """The upstream's environment interface. Each call shells out to play.py."""
    def __init__(self, environment: BaseEnvironment, loop: asyncio.AbstractEventLoop, info: EnvironmentInfo) -> None:
        super().__init__(environment_info=info, logger=logger, scorecard_id="harbor")
        self._environment = environment
        self._loop = loop

    def step(self, action: GameAction, data: dict[str, Any] | None = None, reasoning: dict[str, Any] | None = None) -> FrameDataRaw:
        coordinates = { k: data[k] for k in ("x", "y") if data and k in data }
        payload = { "id": action.value, **({ "data": coordinates } if coordinates else {}) }

        frame = self._frame("--action", json.dumps(payload))
        frame.action_input = ActionInput(id=action, data=coordinates, reasoning=reasoning or {})

        return frame

    def _frame(self, *args: str) -> FrameDataRaw:
        """Called from upstream's worker thread to hop back to the loop."""
        future = asyncio.run_coroutine_threadsafe(_play(self._environment, args), self._loop)

        frame = _to_raw(future.result())
        self._set_last_response(frame)

        return frame


class ArcAgi3Agent(BaseAgent):
    """Uses upstream's ARC-AGI-3 `manual_rolling` standard harness against a Harbor task."""

    @staticmethod
    def name() -> str:
        return "arc-agi-3-agent"

    def version(self) -> str | None:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    async def run(self, _instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        observation = _to_raw(await _play(environment, ("--observation",)))
        metadata = await asyncio.to_thread(load_game_metadata, observation.game_id)
        info = EnvironmentInfo(game_id=metadata["game_id"], baseline_actions=metadata["baseline_actions"])

        arc_env = HarborEnvironmentWrapper(environment, asyncio.get_running_loop(), info)
        arc_env._set_last_response(observation)

        agent = BenchmarkingAgent(
            card_id="harbor",
            game_id=info.game_id,
            agent_name="benchmarkingagent",
            ROOT_URL="",
            record=False,
            arc_env=arc_env,
            config=self.model_name,
        )

        try:
            await asyncio.to_thread(agent.main)
        except ActionBudgetReached as e:
            logger.info(f"{agent.game_id}: {e}")
            agent.exit_reason = ExitReason.ACTION_BUDGET
            agent.cleanup()

        usage = agent.run_record.total_usage
        context.n_input_tokens = usage.prompt_tokens
        context.n_output_tokens = usage.completion_tokens
        context.n_cache_tokens = usage.cached_tokens
        context.metadata = {
            "upstream_commit": UPSTREAM_COMMIT,
            "model_config_id": self.model_name,
            "exit_reason": agent.exit_reason.value,
            "run_dir": agent.run_dir,
        }
