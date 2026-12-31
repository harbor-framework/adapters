"""Exercise the custom agent through the installed Harbor API without model calls."""

import asyncio
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, cast
from unittest.mock import Mock

import pytest

pytest.importorskip("harbor")

from harbor.agents.factory import AgentFactory
from harbor.agents.installed.base import BaseInstalledAgent, NonZeroAgentExitCodeError
from harbor.environments.base import BaseEnvironment, ExecResult
from harbor.models.agent.context import AgentContext
from jinja2 import Environment, FileSystemLoader

from browsecomp_plus.deep_research_agent import DeepResearchAgent


class RecordingEnvironment:
    """Implement the exercised environment methods without executing commands."""

    def __init__(self, *, fail_installer: bool = False, fail_runner: bool = False):
        self.commands: list[dict[str, Any]] = []
        self.uploads: dict[str, str] = {}
        self.fail_installer = fail_installer
        self.fail_runner = fail_runner

    async def exec(self, command: str, **kwargs: Any) -> ExecResult:
        self.commands.append({"command": command, **kwargs})
        failed = (self.fail_installer and "chmod +x /installed-agent/" in command) or (
            self.fail_runner and "python3 /run_deep_research_agent.py" in command
        )
        return ExecResult(
            return_code=17 if failed else 0,
            stdout="",
            stderr="synthetic command failure" if failed else "",
        )

    async def upload_file(self, source_path: Path, target_path: str) -> None:
        self.uploads[target_path] = source_path.read_text()


def test_actual_harbor_factory_constructs_custom_agent(tmp_path):
    agent = AgentFactory.create_agent_from_import_path(
        "browsecomp_plus.deep_research_agent:DeepResearchAgent",
        logs_dir=tmp_path,
        model_name="openai/gpt-4o",
        max_turns=12,
        max_tokens=345,
    )
    assert isinstance(agent, BaseInstalledAgent)
    assert isinstance(agent, DeepResearchAgent)
    assert agent.version() == "1.0.11"


def test_actual_harbor_setup_uploads_unchanged_runner(tmp_path):
    agent = DeepResearchAgent(logs_dir=tmp_path / "logs", model_name="openai/gpt-4o")
    environment = RecordingEnvironment()
    asyncio.run(agent.setup(cast(BaseEnvironment, environment)))

    assert environment.commands[0]["user"] == "root"
    assert "/installed-agent" in environment.commands[0]["command"]
    assert environment.commands[1]["user"] == "root"
    assert "set -o pipefail" in environment.commands[1]["command"]
    rendered = environment.uploads["/installed-agent/install_deep_research_agent.sh"]
    template_path = agent._install_agent_template_path
    # Reproduce Harbor 0.8's helper locally to establish byte-for-byte rendering
    # equivalence while avoiding its removed public import.
    legacy_rendered = (
        Environment(
            loader=FileSystemLoader(template_path.parent),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        .get_template(template_path.name)
        .render()
    )
    assert rendered == legacy_rendered
    runner = rendered.split("<< 'RUNNER_EOF'\n", 1)[1].split("\nRUNNER_EOF", 1)[0]
    compile(runner, "run_deep_research_agent.py", "exec")
    assert "Exact Answer: {{your succinct, final answer}}" in runner


def test_actual_harbor_setup_propagates_installer_failure(tmp_path):
    agent = DeepResearchAgent(logs_dir=tmp_path)
    environment = RecordingEnvironment(fail_installer=True)
    with pytest.raises(RuntimeError):
        asyncio.run(agent.setup(cast(BaseEnvironment, environment)))


def test_runner_requires_prepared_bm25_before_connecting_to_solver(
    monkeypatch, tmp_path
):
    agent = DeepResearchAgent(logs_dir=tmp_path, model_name="gpt-6.1-terra")
    environment = RecordingEnvironment()
    asyncio.run(agent.setup(cast(BaseEnvironment, environment)))
    rendered = environment.uploads["/installed-agent/install_deep_research_agent.sh"]
    runner = rendered.split("<< 'RUNNER_EOF'\n", 1)[1].split("\nRUNNER_EOF", 1)[0]

    openai = Mock()
    monkeypatch.setitem(sys.modules, "openai", openai)
    monkeypatch.setitem(sys.modules, "transformers", Mock())
    monkeypatch.syspath_prepend(
        str(
            Path(__file__).resolve().parents[1]
            / "src/browsecomp_plus/task-template/environment"
        )
    )
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    monkeypatch.setenv("SEARCH_AGENT_SEARCHER_TYPE", "bm25")
    monkeypatch.setenv("SEARCH_AGENT_INDEX_PATH", str(tmp_path / "absent-index"))
    namespace = {"__name__": "browsecomp_fixture"}
    exec(compile(runner, "run_deep_research_agent.py", "exec"), namespace)
    namespace["parse_args"] = Mock()

    with pytest.raises(FileNotFoundError, match="Prepare indices/bm25 on the host"):
        namespace["main"]()
    openai.OpenAI.assert_not_called()


def test_runner_propagates_prediction_write_failure(monkeypatch, tmp_path):
    agent = DeepResearchAgent(logs_dir=tmp_path)
    environment = RecordingEnvironment()
    asyncio.run(agent.setup(cast(BaseEnvironment, environment)))
    rendered = environment.uploads["/installed-agent/install_deep_research_agent.sh"]
    runner = rendered.split("<< 'RUNNER_EOF'\n", 1)[1].split("\nRUNNER_EOF", 1)[0]
    monkeypatch.setitem(sys.modules, "openai", Mock())
    monkeypatch.setitem(sys.modules, "transformers", Mock())
    namespace = {"__name__": "browsecomp_fixture"}
    exec(compile(runner, "run_deep_research_agent.py", "exec"), namespace)
    namespace["Path"] = lambda path: tmp_path / path.lstrip("/")

    prediction = tmp_path / "app/prediction.txt"
    prediction.mkdir(parents=True)
    with pytest.raises(IsADirectoryError):
        namespace["write_answer_files"]("synthetic answer")


def test_actual_harbor_run_preserves_prompt_and_env_precedence(monkeypatch, tmp_path):
    monkeypatch.setenv("MAX_TURNS", "999")
    monkeypatch.setenv("OPENAI_API_KEY", "host-fixture-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "unrelated-fixture-token")
    monkeypatch.setenv("BROWSECOMP_JUDGE_API_KEY", "judge-fixture-token")
    prompt = tmp_path / "prompt.j2"
    prompt.write_text("Preserve this question:\n{{ instruction }}")
    agent = DeepResearchAgent(
        logs_dir=tmp_path,
        model_name="openai/gpt-4o",
        prompt_template_path=prompt,
        max_turns=50,
        max_tokens=10000,
        temperature=0.2,
        extra_env={
            "OPENAI_API_KEY": "agent-fixture-token",
            "OPENAI_BASE_URL": "https://solver.example/v1",
            "MAX_TURNS": "7",
            "MAX_TOKENS": "456",
            "SEARCH_AGENT_INDEX_PATH": "/app/indices/bm25",
        },
    )
    environment = RecordingEnvironment()
    instruction = "A question with 'quotes', $(literal), and\na second line."
    asyncio.run(agent.run(instruction, environment, AgentContext()))

    assert len(environment.commands) == 1
    executed = environment.commands[0]
    outer = shlex.split(executed["command"])
    bash_start = outer.index("bash")
    assert outer[bash_start : bash_start + 3] == ["bash", "-o", "pipefail"]
    assert outer[bash_start + 3] == "-c"
    arguments = shlex.split(outer[bash_start + 4])
    assert arguments[arguments.index("--instruction") + 1] == (
        f"Preserve this question:\n{instruction}"
    )
    assert arguments[arguments.index("--max-iterations") + 1] == "7"
    assert arguments[arguments.index("--max-output-tokens") + 1] == "456"
    assert arguments[arguments.index("--temperature") + 1] == "0.2"
    assert executed["user"] is None
    assert executed["env"]["OPENAI_API_KEY"] == "agent-fixture-token"
    assert executed["env"]["OPENAI_BASE_URL"] == "https://solver.example/v1"
    assert "ANTHROPIC_API_KEY" not in executed["env"]
    assert "BROWSECOMP_JUDGE_API_KEY" not in executed["env"]
    assert executed["env"]["SEARCH_AGENT_INDEX_PATH"] == "/app/indices/bm25"
    assert "set -o pipefail" in executed["command"]


def test_shell_pipeline_preserves_runner_exit_and_log(tmp_path, monkeypatch):
    runner = tmp_path / "python3"
    runner.write_text("#!/bin/sh\nprintf 'synthetic runner output\\n'\nexit 17\n")
    runner.chmod(0o700)
    monkeypatch.setenv("PATH", os.pathsep.join([str(tmp_path), os.environ["PATH"]]))
    log_path = tmp_path / "deep-research-agent.txt"

    class LocalShell(RecordingEnvironment):
        async def exec(self, command: str, **kwargs: Any) -> ExecResult:
            command = command.replace(
                "/logs/agent/deep-research-agent.txt", shlex.quote(str(log_path))
            )
            result = subprocess.run(
                ["/bin/sh", "-c", command], capture_output=True, text=True, check=False
            )
            return ExecResult(
                return_code=result.returncode,
                stdout=result.stdout,
                stderr=result.stderr,
            )

    agent = DeepResearchAgent(logs_dir=tmp_path, model_name="openai/gpt-4o")
    with pytest.raises(NonZeroAgentExitCodeError, match=r"exit 17\b"):
        asyncio.run(agent.run("Synthetic question", LocalShell(), AgentContext()))
    assert log_path.read_text() == "synthetic runner output\n"


def test_actual_harbor_run_propagates_runner_failure(tmp_path):
    agent = DeepResearchAgent(logs_dir=tmp_path, model_name="openai/gpt-4o")
    with pytest.raises(RuntimeError):
        asyncio.run(
            agent.run(
                "Synthetic question",
                RecordingEnvironment(fail_runner=True),
                AgentContext(),
            )
        )


def test_run_rejects_missing_model_before_execution(tmp_path):
    agent = DeepResearchAgent(logs_dir=tmp_path)
    environment = RecordingEnvironment()
    with pytest.raises(ValueError, match="Model name is required"):
        asyncio.run(agent.run("Synthetic question", environment, AgentContext()))
    assert environment.commands == []


def test_current_harbor_context_accepts_latest_trajectory_usage(tmp_path):
    trajectories = tmp_path / "trajectories"
    trajectories.mkdir()
    stale = trajectories / "stale.json"
    stale.write_text(json.dumps({"usage": {"input_tokens": 1}}))
    os.utime(stale, (1, 1))
    latest = trajectories / "latest.json"
    latest.write_text(
        json.dumps(
            {
                "usage": {
                    "input_tokens": 123,
                    "output_tokens": 45,
                    "input_tokens_cached": 67,
                },
                "metadata": {"model": "fixture-model", "max_tokens": 456},
                "query_id": "synthetic",
                "tool_call_counts": {"search": 2},
                "retrieved_docids": ["fixture-doc"],
                "status": "completed",
            }
        )
    )
    context = AgentContext()
    agent = DeepResearchAgent(logs_dir=tmp_path)
    agent.populate_context_post_run(context)
    assert context.n_input_tokens == 123
    assert context.n_output_tokens == 45
    assert context.n_cache_tokens == 67
    assert context.metadata is not None
    assert context.metadata["trajectory_file"] == str(latest)
    assert context.metadata["query_id"] == "synthetic"
