"""Tests of FMBenchParityAgent against a stand-in harness and a stand-in
environment: no Docker, no model, no FM-Bench checkout.

The agent imports Harbor, so these are skipped unless Harbor is installed:

    cd src/fm-bench && uv run --python 3.13 --with harbor python -m pytest

(`python -m pytest`, not a bare `pytest`: the latter can start without the
--with packages, and then this whole file is skipped.)
"""

from __future__ import annotations

import asyncio
import base64
import json
import shlex
import sys
import textwrap
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from fm_bench.adapter import tree_hash

# the agent imports Harbor: without Harbor the whole module is skipped
AgentContext = pytest.importorskip("harbor.models.agent.context").AgentContext
parity_agent = pytest.importorskip("fm_bench.parity_agent")
FMBenchParityAgent = parity_agent.FMBenchParityAgent
FMBenchParityRunError = parity_agent.FMBenchParityRunError

FAKE = {
    "engine/__init__.py": "",
    "engine/actions/__init__.py": "",
    "engine/actions/validate.py": """
        class ValidationError(Exception):
            pass
        """,
    "runner/__init__.py": "",
    "runner/keys.py": """
        import os
        def provider_for_model(model):
            return "test"
        def find_api_key(provider):
            return os.environ.get("FM_BENCH_TEST_KEY")
        """,
    # the test sets PLAY to the function the harness's play() runs
    "runner/llm_agent.py": """
        PLAY = None
        class _Cost:
            def summary(self):
                return {"input_tokens": 1, "output_tokens": 2, "cost_usd": 0.5}
        class _Client:
            adapter_name = "stand-in-client"
        class LLMAgent:
            def __init__(self, **kwargs):
                self.kwargs = kwargs
                self.cost = _Cost()
                self.adapter = kwargs.get("adapter") or _Client()
            def play(self, game):
                return PLAY(self, game)
        """,
    # the original side's function for run_benchmark.py --base-url
    "run_benchmark.py": """
        import os
        class _GatewayClient:
            adapter_name = "stand-in-client@gateway"
            def __init__(self, base_url, api_key, model):
                self.base_url, self.api_key, self.model = base_url, api_key, model
        def gateway_adapter_factory(base_url, api_key_env):
            key = os.environ.get(api_key_env)
            if not key:
                raise SystemExit(f"{api_key_env} is not set")
            return lambda model: _GatewayClient(base_url, key, model)
        """,
    "score/__init__.py": "",
    "params.yaml": "k: 1\n",
}


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """A directory with the modules the agent imports from an FM-Bench checkout."""
    root = tmp_path / "fake-fm-bench"
    for rel, text in FAKE.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    monkeypatch.setenv("FM_BENCH_TEST_KEY", "not-a-real-key")
    path_before = list(sys.path)

    def forget():
        for name in [m for m in sys.modules
                     if m.split(".")[0] in ("engine", "runner", "run_benchmark")]:
            del sys.modules[name]

    forget()
    yield root
    forget()
    sys.path[:] = path_before


class Environment:
    """Answers `fm rpc <payload>` like the agent container would."""

    def __init__(self, delay: float = 0.0):
        self.calls: list[tuple[str | None, dict]] = []
        self.delay = delay

    async def exec(self, command: str, timeout_sec=None):
        argv = shlex.split(command)
        assert argv[:2] == ["fm", "rpc"]
        body = json.loads(base64.b64decode(argv[2]))
        self.calls.append((body["name"], body["args"]))
        if self.delay:
            await asyncio.sleep(self.delay)
        out = {"stop_id": "s0001"} if body["name"] is None else {"ok": True}
        return SimpleNamespace(return_code=0, stdout=json.dumps(out) + "\n", stderr="")


def _agent(root: Path, tmp_path: Path, **kwargs) -> FMBenchParityAgent:
    logs = tmp_path / "logs"
    logs.mkdir(exist_ok=True)
    return FMBenchParityAgent(logs_dir=logs, model_name="test-model",
                              fmbench_root=str(root), **kwargs)


def _set_play(play) -> None:
    import runner.llm_agent as harness  # the fake, once the agent imported it
    harness.PLAY = play


def _run(root, tmp_path, env, play, context=None):
    """One run() with `play` as the harness. The fake harness module is put on
    the path here the same way the agent does it, so PLAY can be set first."""
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    _set_play(play)
    context = context or AgentContext()
    asyncio.run(_agent(root, tmp_path).run("", env, context))
    return context


def test_run_forwards_calls_and_reports_cost_and_hashes(checkout, tmp_path):
    def play(llm, game):
        assert game.start() == {"stop_id": "s0001"}
        assert game.call_tool("get_table", {"n": 3}) == {"ok": True}
        return {"s_final": 7.0, "settle_reason": "completed", "diagnostics": {"d": 1},
                "cost": {"input_tokens": 10, "cache_read_tokens": 4,
                         "cache_write_tokens": 1, "output_tokens": 6, "cost_usd": 0.25}}

    env = Environment()
    context = _run(checkout, tmp_path, env, play)
    assert env.calls == [(None, {}), ("get_table", {"n": 3})]
    assert context.n_input_tokens == 15
    assert context.n_cache_tokens == 4
    assert context.n_output_tokens == 6
    assert context.cost_usd == 0.25
    assert context.metadata["s_final_seen_by_agent"] == 7.0
    assert context.metadata["provider_adapter"] == "stand-in-client"
    assert context.metadata["harness_hash"] == tree_hash(checkout, ("runner",))
    assert context.metadata["checkout_engine_hash"] == tree_hash(checkout)


def test_harness_gets_the_paper_settings(checkout, tmp_path):
    seen = {}

    def play(llm, game):
        seen.update(llm.kwargs)
        return {}

    _run(checkout, tmp_path, Environment(), play)
    assert seen["model"] == "test-model"
    assert (seen["max_tokens"], seen["soft_turn_limit"], seen["hard_turn_limit"]) == (8000, 40, 60)
    assert seen["memory_mode"] == "flat"
    assert seen["cap_mode"] == "settle"
    assert seen["spend_cap_usd"] == 400.0
    # no gateway unless asked for: the runner picks the provider's own client
    assert seen["adapter"] is None
    assert seen["api_key"] == "not-a-real-key"


def test_an_error_in_the_harness_is_one_exception_type(checkout, tmp_path):
    def play(llm, game):
        game.start()
        raise TimeoutError("read timed out")

    with pytest.raises(FMBenchParityRunError, match="TimeoutError: read timed out") as e:
        _run(checkout, tmp_path, Environment(), play)
    assert isinstance(e.value.__cause__, TimeoutError)


def test_a_failed_tool_delivery_is_the_same_type(checkout, tmp_path):
    class Broken(Environment):
        async def exec(self, command, timeout_sec=None):
            return SimpleNamespace(return_code=7, stdout="", stderr="connection refused")

    with pytest.raises(FMBenchParityRunError, match="fm rpc None failed"):
        _run(checkout, tmp_path, Broken(), lambda llm, game: game.start())


def test_a_missing_key_is_the_same_type(checkout, tmp_path, monkeypatch):
    monkeypatch.delenv("FM_BENCH_TEST_KEY")
    env = Environment()
    with pytest.raises(FMBenchParityRunError, match="API key"):
        _run(checkout, tmp_path, env, lambda llm, game: {})
    assert env.calls == []


def test_the_checkout_is_on_the_path_once(checkout, tmp_path):
    for _ in range(3):
        _run(checkout, tmp_path, Environment(), lambda llm, game: {})
    assert sys.path.count(str(checkout)) == 1


def _gateway_agent(checkout, tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir(exist_ok=True)
    return FMBenchParityAgent(
        logs_dir=logs, model_name="google/gemini-3-flash-preview",
        fmbench_root=str(checkout), gateway_base_url="http://127.0.0.1:9/v1",
        gateway_api_key_env="GATEWAY_KEY")


def test_a_gateway_uses_the_original_sides_client(checkout, tmp_path, monkeypatch):
    monkeypatch.setenv("GATEWAY_KEY", "gateway-key")
    seen = {}

    def play(llm, game):
        seen.update(llm.kwargs)
        return {}

    if str(checkout) not in sys.path:
        sys.path.insert(0, str(checkout))
    _set_play(play)
    context = AgentContext()
    asyncio.run(_gateway_agent(checkout, tmp_path).run("", Environment(), context))
    client = seen["adapter"]  # built by run_benchmark.gateway_adapter_factory
    assert client.base_url == "http://127.0.0.1:9/v1"
    # the named variable, not the provider key that is also in the environment
    assert client.api_key == "gateway-key"
    assert seen["api_key"] == "unused"
    # the id goes to the gateway as given; a direct run would strip "google/"
    assert client.model == seen["model"] == "google/gemini-3-flash-preview"
    assert context.metadata["provider_adapter"] == "stand-in-client@gateway"


def test_a_gateway_needs_a_checkout_with_the_option(checkout, tmp_path, monkeypatch):
    monkeypatch.setenv("GATEWAY_KEY", "gateway-key")
    (checkout / "run_benchmark.py").write_text("")  # a commit before --base-url
    if str(checkout) not in sys.path:
        sys.path.insert(0, str(checkout))
    _set_play(lambda llm, game: {})
    env = Environment()
    with pytest.raises(FMBenchParityRunError, match="no gateway option"):
        asyncio.run(_gateway_agent(checkout, tmp_path).run("", env, AgentContext()))
    assert env.calls == []


def test_a_direct_run_strips_the_provider_prefix(checkout, tmp_path):
    seen = {}

    def play(llm, game):
        seen.update(llm.kwargs)
        return {}

    if str(checkout) not in sys.path:
        sys.path.insert(0, str(checkout))
    _set_play(play)
    logs = tmp_path / "logs"
    logs.mkdir()
    agent = FMBenchParityAgent(logs_dir=logs, model_name="google/gemini-3-flash-preview",
                               fmbench_root=str(checkout))
    asyncio.run(agent.run("", Environment(), AgentContext()))
    assert seen["model"] == "gemini-3-flash-preview"


@pytest.mark.parametrize("kwargs", [{"gateway_base_url": "http://127.0.0.1:9/v1"},
                                    {"gateway_api_key_env": "GATEWAY_KEY"}])
def test_a_gateway_needs_both_options(checkout, tmp_path, kwargs):
    with pytest.raises(ValueError, match="go together"):
        _agent(checkout, tmp_path, **kwargs)


def test_a_missing_gateway_key_is_the_run_error(checkout, tmp_path, monkeypatch):
    monkeypatch.delenv("GATEWAY_KEY", raising=False)
    if str(checkout) not in sys.path:
        sys.path.insert(0, str(checkout))
    _set_play(lambda llm, game: {})
    agent = _agent(checkout, tmp_path, gateway_base_url="http://127.0.0.1:9/v1",
                   gateway_api_key_env="GATEWAY_KEY")
    env = Environment()
    with pytest.raises(FMBenchParityRunError, match="GATEWAY_KEY"):
        asyncio.run(agent.run("", env, AgentContext()))
    assert env.calls == []


def test_harbor_keeps_the_name_base_url(checkout, tmp_path):
    # why the option is gateway_base_url: Harbor refuses its own base_url for
    # an agent that declares no model connection
    with pytest.raises(ValueError, match="inference connection overrides"):
        _agent(checkout, tmp_path, base_url="http://127.0.0.1:9/v1")


def test_cancellation_stops_the_worker_thread(checkout, tmp_path):
    finished = threading.Event()
    ended_with: list[BaseException] = []

    def play(llm, game):
        # a harness that never stops by itself: one tool call after another
        try:
            game.start()
            while True:
                game.call_tool("tick", {})
                time.sleep(0.005)
        except BaseException as e:
            ended_with.append(e)
            raise
        finally:
            finished.set()

    env = Environment(delay=0.005)
    if str(checkout) not in sys.path:
        sys.path.insert(0, str(checkout))
    _set_play(play)

    async def scenario():
        agent = _agent(checkout, tmp_path)
        task = asyncio.create_task(agent.run("", env, AgentContext()))
        for _ in range(2000):  # a run that fails early fails the test, not hangs it
            if len(env.calls) >= 5 or task.done():
                break
            await asyncio.sleep(0.005)
        assert len(env.calls) >= 5, "the harness did not start playing"
        task.cancel()  # what Harbor does at the agent timeout
        sent_before = len(env.calls)
        with pytest.raises(asyncio.CancelledError):
            await task
        # the event loop keeps running, as it does in a Harbor job
        for _ in range(400):
            if finished.is_set():
                break
            await asyncio.sleep(0.005)
        sent_when_stopped = len(env.calls)
        await asyncio.sleep(0.1)
        return sent_before, sent_when_stopped, len(env.calls)

    sent_before, sent_when_stopped, sent_later = asyncio.run(scenario())
    assert finished.is_set(), "the worker thread is still running"
    assert isinstance(ended_with[0], RuntimeError)
    assert "the run has ended" in str(ended_with[0])
    # at most the call that was already on its way when the run was cancelled
    assert sent_when_stopped <= sent_before + 1
    assert sent_later == sent_when_stopped
