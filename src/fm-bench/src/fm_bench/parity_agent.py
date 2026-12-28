"""Harbor agent for FM-Bench parity runs (adapter Scenario 3).

It runs the ORIGINAL FM-Bench harness, runner.llm_agent.LLMAgent, unmodified,
against the task's game sidecar. The only substitution is the game object:
RemoteGame forwards each tool call to `fm rpc` inside the agent container.

Defaults are the harness settings of the paper's Solo runs (stamped in every
run manifest): max_tokens 8000, soft/hard turn limits 40/60, flat memory,
temperature 0 (fixed inside LLMAgent).

Usage:
  export FMBENCH_ROOT=/path/to/FM-Bench        # runner/ and engine/ are imported from here
  export ANTHROPIC_API_KEY=...                 # or OPENAI_API_KEY / GEMINI_API_KEY / ...
  PYTHONPATH=src/fm-bench/src uvx --from harbor \\
      --with-requirements $FMBENCH_ROOT/requirements.txt \\
      harbor run -c src/fm-bench/run_fm-bench_parity.yaml

The model is `model_name` in that config. Use the config: it marks a run that
stops on an error as not graded. Without it Harbor scores the unfinished game
as abandoned.

Through a gateway: `--ak gateway_base_url=<url> --ak gateway_api_key_env=<VAR>`
sends every model call to an OpenAI-compatible endpoint, as `run_benchmark.py
--base-url <url> --api-key-env <VAR>` does on the original side. Use it on
both sides or on neither.

The original runner runs inside Harbor's Python process, so that process needs
the runner's packages (requirements.txt); Harbor alone does not ship `anthropic`.

The matching original-side command is in the adapter README.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import shlex
import sys
import threading
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from fm_bench.adapter import tree_hash
from fm_bench.remote_game import RemoteGame


class _Recorder:
    """Writes the trajectory to the trial's agent log dir (LLMAgent hooks)."""

    def __init__(self, logs_dir: Path):
        self.dir = logs_dir
        self.dir.mkdir(parents=True, exist_ok=True)

    def _append(self, name: str, rec: dict) -> None:
        with open(self.dir / name, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, sort_keys=True, default=str) + "\n")

    def action(self, stop_id, tool, args) -> None:
        self._append("actions.jsonl", {"args": args, "stop_id": stop_id,
                                       "tool": tool, "type": "action"})

    def turn(self, stop_id, turn, text, tool_calls, served_model=None) -> None:
        self._append("transcript.jsonl", {
            "served_model": served_model, "stop_id": stop_id, "text": text,
            "tool_calls": tool_calls, "turn": turn})

    def stop_end(self, stop_id, cost_summary, diagnostics, error_codes=None) -> None:
        self._append("actions.jsonl", {"stop_id": stop_id, "type": "stop_end"})
        self._append("stops.jsonl", {"cost": cost_summary, "diagnostics": diagnostics,
                                     "error_codes": error_codes or {},
                                     "stop_id": stop_id})

    def suspend(self, cost_summary) -> None:
        self._append("stops.jsonl", {"cost": cost_summary, "type": "suspended"})

    def finish(self, result) -> None:
        (self.dir / "result.json").write_text(
            json.dumps(result, indent=1, sort_keys=True, default=str), encoding="utf-8")


class FMBenchParityRunError(RuntimeError):
    """The harness run stopped on an error instead of playing the game out.

    Examples: a model call that failed after the runner's retries, a tool call
    that could not be delivered to the sidecar, a missing API key. The original
    harness crashes on these and the run is not scored. Harbor would grade an
    exception it does not know and count the reward, and the sidecar would
    settle the unfinished game as abandoned. Every error of run() is therefore
    raised as this one type, which run_fm-bench_parity.yaml marks as not graded
    (override_error_policy).
    """


class FMBenchParityAgent(BaseAgent):
    """Runs the original LLMAgent on the host; only its tool calls enter the task.

    The model loop, prompts, retries and cost accounting are the original
    runner's. Each tool call is one `fm rpc` command executed in the agent
    container, which forwards it to the game sidecar.
    """

    def __init__(self, *args, fmbench_root: str | None = None,
                 max_tokens: int = 8000, soft_turn_limit: int = 40,
                 hard_turn_limit: int = 60, memory_mode: str = "flat",
                 spend_cap_usd: float | None = 400.0,
                 rpc_timeout_sec: int = 900,
                 gateway_base_url: str | None = None,
                 gateway_api_key_env: str | None = None, **kwargs):
        # The two gateway options are the harness's own. They are not named
        # base_url: Harbor keeps that name for agents that declare a model
        # connection and refuses it for this one.
        super().__init__(*args, **kwargs)
        if bool(gateway_base_url) != bool(gateway_api_key_env):
            raise ValueError(
                "gateway_base_url and gateway_api_key_env go together: the key "
                "for a gateway is read from the variable you name, so that a "
                "provider key in the environment is never sent to another host")
        self._gateway_url = gateway_base_url
        self._gateway_key_env = gateway_api_key_env
        self._root = Path(fmbench_root or os.environ.get("FMBENCH_ROOT", "")).resolve()
        self._max_tokens = max_tokens
        self._soft = soft_turn_limit
        self._hard = hard_turn_limit
        self._memory_mode = memory_mode
        self._spend_cap = spend_cap_usd
        self._rpc_timeout = rpc_timeout_sec

    @staticmethod
    def name() -> str:
        return "fm-bench-parity-agent"

    def version(self) -> str | None:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    async def run(self, instruction: str, environment: BaseEnvironment,
                  context: AgentContext) -> None:
        try:
            await self._play(environment, context)
        except Exception as e:
            # one type name for Harbor's error policy; the cause is chained and
            # stays in the trial's traceback
            raise FMBenchParityRunError(f"{type(e).__name__}: {e}") from e

    async def _play(self, environment: BaseEnvironment, context: AgentContext) -> None:
        if not (self._root / "runner" / "llm_agent.py").exists():
            raise RuntimeError("set FMBENCH_ROOT (or fmbench_root=) to an FM-Bench "
                               "checkout: the original runner is imported from it")
        if not self.model_name:
            raise RuntimeError("model_name is required")
        # the original harness is imported from the checkout, not vendored.
        # One entry per process: a job runs several trials in one interpreter.
        if str(self._root) not in sys.path:
            sys.path.insert(0, str(self._root))
        from engine.actions.validate import ValidationError
        from runner.keys import find_api_key, provider_for_model
        from runner.llm_agent import LLMAgent

        if self._gateway_url:
            # A gateway: the client is built by the function the original side
            # uses for run_benchmark.py --base-url, so both sides construct the
            # same client and record the same provider_adapter. The runner
            # sends the model id to the endpoint unchanged and uses its
            # OpenAI-compatible client for every model.
            model = self.model_name
            if not os.environ.get(self._gateway_key_env):
                raise RuntimeError(f"the variable {self._gateway_key_env} "
                                   "(gateway_api_key_env) is not set")
            try:
                from run_benchmark import gateway_adapter_factory
            except ImportError as e:
                raise RuntimeError(
                    "this FM-Bench checkout has no gateway option "
                    "(run_benchmark.gateway_adapter_factory); use the commit "
                    "pinned in fm_bench/adapter.py") from e
            try:
                adapter = gateway_adapter_factory(
                    self._gateway_url, self._gateway_key_env)(model)
            except SystemExit as e:  # the factory is written for a command line
                raise RuntimeError(str(e)) from e
            key = "unused"  # as on the original side: the adapter holds the key
        else:
            adapter = None
            # the original runner takes bare provider model ids
            model = self.model_name.split("/", 1)[1] if (
                self.model_name.split("/", 1)[0] in ("anthropic", "openai", "google", "gemini")
            ) else self.model_name
            provider = provider_for_model(model)
            key = find_api_key(provider)
            if key is None:
                raise RuntimeError(f"no {provider} API key found in the environment")

        loop = asyncio.get_running_loop()
        # set when this coroutine is left, however it is left (see below)
        ended = threading.Event()

        def rpc(name: str | None, args: dict) -> dict:
            # called from the worker thread that runs the synchronous runner
            if ended.is_set():
                raise RuntimeError("the run has ended; no further call is sent")
            payload = base64.b64encode(
                json.dumps({"name": name, "args": args}).encode("utf-8")).decode("ascii")
            fut = asyncio.run_coroutine_threadsafe(
                environment.exec(f"fm rpc {shlex.quote(payload)}",
                                 timeout_sec=self._rpc_timeout), loop)
            res = fut.result()
            if res.return_code != 0:
                raise RuntimeError(f"fm rpc {name} failed ({res.return_code}): "
                                   f"{(res.stderr or res.stdout or '')[-400:]}")
            return json.loads((res.stdout or "").strip().splitlines()[-1])

        # cap_mode "settle": a run that hits the spend cap stops and is scored
        # as it stands, as in the paper's runs
        llm = LLMAgent(model=model, api_key=key, adapter=adapter,
                       spend_cap_usd=self._spend_cap,
                       verbose=False, recorder=_Recorder(Path(self.logs_dir)),
                       max_tokens=self._max_tokens, soft_turn_limit=self._soft,
                       hard_turn_limit=self._hard, memory_mode=self._memory_mode,
                       cap_mode="settle")
        # the runner's provider client, read before the run as the original
        # side's manifest does (through a gateway the name ends in "@gateway")
        provider_adapter = getattr(getattr(llm, "adapter", None), "adapter_name", None)
        game = RemoteGame(rpc, ValidationError)
        # LLMAgent.play is synchronous: run it in a worker thread so the event
        # loop stays free to execute its rpc calls
        try:
            result = await asyncio.to_thread(llm.play, game)
        finally:
            # asyncio cannot stop a worker thread. When Harbor cancels this
            # coroutine (the agent timeout), the thread is still inside the
            # runner; with the flag set its next tool call raises and ends it.
            # A tool call that is already on its way at that moment is still
            # delivered, and a model call that is in flight still completes.
            ended.set()

        # report tokens and cost to Harbor; the reward comes from the verifier
        cost = result.get("cost") or llm.cost.summary()
        context.n_input_tokens = (cost.get("input_tokens", 0)
                                  + cost.get("cache_read_tokens", 0)
                                  + cost.get("cache_write_tokens", 0))
        context.n_cache_tokens = cost.get("cache_read_tokens", 0)
        context.n_output_tokens = cost.get("output_tokens", 0)
        context.cost_usd = cost.get("cost_usd")
        context.metadata = {"diagnostics": result.get("diagnostics"),
                            "s_final_seen_by_agent": result.get("s_final"),
                            "settle_reason": result.get("settle_reason"),
                            "provider_adapter": provider_adapter,
                            # which code ran: the harness (runner/) and the engine
                            # of the checkout it builds its prompts from. The
                            # engine that played the game is the sidecar's; its
                            # hash is in the verifier's result.json and must equal
                            # checkout_engine_hash.
                            "harness_hash": tree_hash(self._root, ("runner",)),
                            "checkout_engine_hash": tree_hash(self._root)}
