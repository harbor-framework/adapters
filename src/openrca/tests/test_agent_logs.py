"""Check context reporting with mounted and remote agent logs."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from harbor.models.agent.context import AgentContext

from openrca.openrca_agent import OpenRCAParityAgent


def test_setup_uploads_runner_and_prompts(tmp_path: Path) -> None:
    agent = OpenRCAParityAgent(logs_dir=tmp_path, model_name="test-model")
    environment = SimpleNamespace(
        upload_file=AsyncMock(), upload_dir=AsyncMock(), exec=AsyncMock()
    )

    asyncio.run(agent.setup(environment))

    assert environment.upload_dir.await_count == 2
    environment.upload_dir.assert_any_await(
        agent._runner_path.parent / "upstream_prompts", "/upstream_prompts"
    )
    environment.upload_dir.assert_any_await(
        agent._runner_path.parent / "upstream_runtime", "/upstream_runtime"
    )


def test_openrouter_key_requires_base_url(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    agent = OpenRCAParityAgent(logs_dir=tmp_path, model_name="test-model")

    with pytest.raises(ValueError, match="OPENAI_BASE_URL"):
        agent._agent_env()


def test_remote_summary_is_downloaded_before_context_is_recorded(
    tmp_path: Path,
) -> None:
    agent = OpenRCAParityAgent(logs_dir=tmp_path, model_name="test-model")
    environment = SimpleNamespace(
        upload_file=AsyncMock(),
        exec=AsyncMock(return_value=SimpleNamespace(return_code=0)),
        download_file=AsyncMock(),
    )

    async def download_file(source_path: str, target_path: Path) -> None:
        assert source_path == "/logs/agent/openrca-parity-agent.json"
        target_path.write_text(
            json.dumps(
                {
                    "input_tokens": 31,
                    "output_tokens": 9,
                    "status": "completed",
                    "model": "test-model",
                }
            )
        )

    environment.download_file.side_effect = download_file
    context = AgentContext()
    asyncio.run(agent.run("instruction", environment, context))

    assert environment.exec.await_args.kwargs["cwd"] == "/workspace"
    environment.download_file.assert_awaited_once()
    assert context.n_input_tokens == 31
    assert context.n_output_tokens == 9
    assert context.metadata["status"] == "completed"
    assert context.metadata["normalized_model"] == "test-model"


def test_mounted_summary_is_used_without_download(tmp_path: Path) -> None:
    agent = OpenRCAParityAgent(logs_dir=tmp_path, model_name="test-model")
    environment = SimpleNamespace(
        upload_file=AsyncMock(),
        download_file=AsyncMock(),
    )

    async def run_command(**kwargs: object) -> SimpleNamespace:
        (tmp_path / "openrca-parity-agent.json").write_text(
            json.dumps({"input_tokens": 7, "output_tokens": 3, "status": "completed"})
        )
        return SimpleNamespace(return_code=0)

    environment.exec = AsyncMock(side_effect=run_command)
    context = AgentContext()
    asyncio.run(agent.run("instruction", environment, context))

    environment.download_file.assert_not_awaited()
    assert context.n_input_tokens == 7
    assert context.n_output_tokens == 3
    assert context.metadata["status"] == "completed"
