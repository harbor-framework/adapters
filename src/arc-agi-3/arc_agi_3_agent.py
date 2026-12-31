"""
Harbor agent for ARC-AGI-3 that runs the upstream BenchmarkingAgent from arc-agi-3-benchmarking.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shlex
import shutil
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from arc_agi import EnvironmentWrapper
from arc_agi.models import EnvironmentInfo
from arc_agi_3.adapter import AGENT_TIMEOUT_SEC, load_game_metadata
from arcengine import ActionInput, FrameDataRaw, GameAction, GameState
from benchmarking.agent import BenchmarkingAgent
from benchmarking.base import ExitReason
from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

logger = logging.getLogger(__name__)

PLAY = "/workspace/play.py"
EXEC_TIMEOUT_SEC = 300
BENCHMARKING_COMMIT = "02e40f87e9fdfe0708b2c91dfe7ca18d6b980347"


def _task_agent_timeout_sec(environment: BaseEnvironment) -> float:
    """Return the task's `[agent] timeout_sec` from its task.toml, or AGENT_TIMEOUT_SEC if unavailable."""
    try:
        task_toml = Path(environment.environment_dir).parent / "task.toml"

        return float(tomllib.loads(task_toml.read_text())["agent"]["timeout_sec"])
    except (AttributeError, OSError, KeyError, TypeError, ValueError, tomllib.TOMLDecodeError):
        logger.warning(f"Could not read the task's agent timeout, using {AGENT_TIMEOUT_SEC}s")

        return AGENT_TIMEOUT_SEC


class ActionBudgetReached(RuntimeError):
    """
    Runtime error when the sidecar refused an action
    because the level's action budget is spent.
    """


async def _play(environment: BaseEnvironment, args: tuple[str, ...]) -> dict[str, Any]:
    """Run one play.py instance in the task container and return its JSON."""
    command = " ".join(["python3", PLAY, *map(shlex.quote, args)])
    result = await environment.exec(command=command, timeout_sec=EXEC_TIMEOUT_SEC)
    stdout = result.stdout or ""

    try:
        payload = json.loads(stdout[stdout.find("{") : stdout.rfind("}") + 1])
    except json.JSONDecodeError:
        raise RuntimeError(f"`{command}` returned no JSON (return code {result.return_code}): {result.stderr}")

    if payload.get("error_code") == "action_budget_reached":
        raise ActionBudgetReached(payload["error"])

    if "error" in payload:
        raise RuntimeError(f"`{command}` failed: {payload["error"]}")

    return payload


def _to_raw(payload: dict[str, Any], game_id: str) -> FrameDataRaw:
    """Build the FrameDataRaw out of a frame."""
    raw = FrameDataRaw()
    raw.game_id = game_id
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

        frame = _to_raw(future.result(), self.environment_info.game_id)
        self._set_last_response(frame)

        return frame


class ArcAgi3Agent(BaseAgent):
    """Runs upstream's ARC-AGI-3 `BenchmarkingAgent` with the model config's harness against a Harbor task."""

    def __init__(self, *args: Any, extra_env: dict[str, str] | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._extra_env = extra_env or {}

    @staticmethod
    def name() -> str:
        return "arc-agi-3-agent"

    def version(self) -> str | None:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        task_id = environment.environment_name.split("__")[-1]  # e.g., `arc-agi-3__ar25-0c556536`
        metadata = await asyncio.to_thread(load_game_metadata, task_id)
        info = EnvironmentInfo(game_id=metadata["game_id"], baseline_actions=metadata["baseline_actions"])
        observation = _to_raw(await _play(environment, ("--observation",)), info.game_id)

        arc_env = HarborEnvironmentWrapper(environment, asyncio.get_running_loop(), info)
        arc_env._set_last_response(observation)

        # Upstream runs on the host and reads its API keys from os.environ (process-global, so concurrent trials share these values)
        os.environ.update(self._extra_env)

        agent = BenchmarkingAgent(
            card_id="harbor",
            game_id=info.game_id,
            agent_name="benchmarkingagent",
            ROOT_URL="",
            record=False,
            arc_env=arc_env,
            config=self.model_name,
        )

        agent.MAX_RUNTIME_SECONDS = min(agent.MAX_RUNTIME_SECONDS, _task_agent_timeout_sec(environment))
        error = None
        failed_before_first_action = None

        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"arc-agi-3-{info.game_id}")

        try:
            await asyncio.get_running_loop().run_in_executor(executor, agent.main)
        except ActionBudgetReached as e:
            logger.info(f"{agent.game_id}: {e}")
            agent.exit_reason = ExitReason.ACTION_BUDGET
            agent.cleanup()
        except Exception as e:
            logger.exception(f"{agent.game_id}: upstream agent failed")
            error = f"{type(e).__name__}: {e}"
            agent.cleanup()

            if agent.action_counter == 0:
                failed_before_first_action = e
        finally:
            executor.shutdown(wait=False)

        # Keep upstream's run logs
        run_dir = Path(agent.run_dir)

        if run_dir.is_dir():
            try:
                run_dir = Path(shutil.move(run_dir, self.logs_dir / "benchmarking"))
            except OSError:
                logger.exception(f"{agent.game_id}: could not move {run_dir} into {self.logs_dir}")

        usage = agent.run_record.total_usage
        context.n_input_tokens = usage.prompt_tokens
        context.n_output_tokens = usage.completion_tokens
        context.n_cache_tokens = usage.cached_tokens
        context.cost_usd = usage.cost or None
        context.metadata = {
            "benchmarking_commit": BENCHMARKING_COMMIT,
            "model_config_id": self.model_name,
            "exit_reason": agent.exit_reason.value,
            "error": error,
            "run_dir": str(run_dir),
        }

        if failed_before_first_action is not None:
            raise failed_before_first_action
