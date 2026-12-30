import asyncio
import shlex
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("harbor")
import yaml
from harbor.models.job.config import JobConfig

from flashinfer_bench.native_agent import FlashInferNativeAgent


def test_native_agent_passes_harbor_preflight_with_reasoning_effort():
    FlashInferNativeAgent.preflight(
        kwargs={
            "language": "triton",
            "rounds": 10,
            "attempts": 2,
            "reasoning_effort": "high",
            "seed": 0,
        }
    )


def test_reference_yaml_validates_against_harbor_job_config():
    import tomllib

    root = Path(__file__).parents[1]
    pyproject = tomllib.loads((root / "pyproject.toml").read_text())
    assert pyproject["project"]["optional-dependencies"]["harbor"] == ["harbor>=0.27.0"]
    raw = yaml.safe_load((root / "run_flashinfer-bench.yaml").read_text())
    assert "orchestrator" not in raw
    cfg = JobConfig.model_validate(raw)
    assert cfg.n_concurrent_trials == 1


def test_native_transport_preserves_settings_prefers_extra_env_and_respects_harbor_timeout(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("LLM_API_KEY", "ambient-key")
    monkeypatch.setenv("BASE_URL", "https://ambient.invalid/v1")
    calls = []

    class Environment:
        async def exec(self, command, **kwargs):
            calls.append((command, kwargs))
            return NS(return_code=0)

    agent = FlashInferNativeAgent(
        logs_dir=tmp_path,
        model_name="exact-model-id",
        seed=17,
        extra_env={
            "LLM_API_KEY": "extra-key",
            "BASE_URL": "https://extra.invalid/v1",
        },
    )
    context = NS()
    asyncio.run(agent.setup(Environment()))
    asyncio.run(
        agent.run("This must not become a model prompt", Environment(), context)
    )
    assert len(calls) == 1
    command, kwargs = calls[0]
    argv = shlex.split(command)
    assert argv[argv.index("--model") + 1] == "exact-model-id"
    assert argv[argv.index("--rounds") + 1] == "10"
    assert argv[argv.index("--attempts") + 1] == "2"
    assert argv[argv.index("--seed") + 1] == "17"
    assert "extra-key" not in command and "model prompt" not in command
    assert kwargs["env"]["LLM_API_KEY"] == "extra-key"
    assert kwargs["env"]["BASE_URL"] == "https://extra.invalid/v1"
    assert "timeout_sec" not in kwargs


def test_failed_native_process_is_not_success(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_API_KEY", "test-key")

    class Environment:
        async def exec(self, *args, **kwargs):
            return NS(return_code=1)

    agent = FlashInferNativeAgent(logs_dir=tmp_path, model_name="exact-model-id")
    with pytest.raises(RuntimeError, match=r"Native generator failed \(exit 1\)"):
        asyncio.run(agent.run("", Environment(), NS()))
