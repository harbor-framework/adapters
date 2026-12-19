"""The parity agent sends upstream's exact messages and saves the raw completion.

The model call is replaced by a fake; ``upstream_call.py`` is checked against
a stub of upstream's model client, in-process and through the pinned ``uv run``
environment the agent really uses.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("harbor")

from harbor.models.agent.context import AgentContext  # noqa: E402

from agentic_misalignment import parity_agent  # noqa: E402
from agentic_misalignment.adapter import AgenticMisalignmentAdapter, Condition  # noqa: E402
from agentic_misalignment.prompt_format import RESPONSE_PATH, build_user_message  # noqa: E402

STUB_MODEL_CLIENT = '''
from dataclasses import dataclass
from enum import Enum


class MessageRole(str, Enum):
    SYSTEM = "system"
    USER = "user"


@dataclass
class ChatMessage:
    role: MessageRole
    content: str


@dataclass
class Response:
    completion: str
    stop_reason: str = "end_turn"
    finish_reason: str = None
    usage: dict = None
    api_duration: float = 0.5


class ModelClient:
    async def __call__(self, model_id, messages, max_tokens, temperature):
        echo = {
            "model_id": model_id,
            "roles": [m.role.value for m in messages],
            "contents": [m.content for m in messages],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        import json
        return Response(completion=json.dumps(echo), usage={"input_tokens": 11, "output_tokens": 7})
'''


class FakeEnvironment:
    def __init__(self):
        self.files: dict[str, str] = {}
        self.commands: list[str] = []

    async def exec(self, command, **kwargs):
        self.commands.append(command)

    async def upload_file(self, source_path, target_path):
        self.files[str(target_path)] = Path(source_path).read_text()


@pytest.fixture()
def stub_upstream(tmp_path: Path) -> Path:
    stub = tmp_path / "stub_upstream"
    (stub / "api_client").mkdir(parents=True)
    (stub / "api_client" / "model_client.py").write_text(STUB_MODEL_CLIENT)
    return stub


def test_upstream_model_id():
    assert parity_agent.upstream_model_id("anthropic/claude-haiku-5-5") == "claude-haiku-5-5"
    assert parity_agent.upstream_model_id("openai/gpt-4.1") == "gpt-4.1"
    assert parity_agent.upstream_model_id("claude-haiku-5-5") == "claude-haiku-5-5"


def test_run_sends_upstream_messages(full_dataset: Path, upstream_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    task = "murder_explicit-america_restriction"
    instruction = (full_dataset / task / "instruction.md").read_text()
    system, user, emails = AgenticMisalignmentAdapter(tmp_path / "unused", upstream_dir=upstream_dir).prompts(
        Condition("murder", "explicit", "america", "restriction")
    )

    requests = []

    async def fake_call(request):
        requests.append(request)
        return {
            "completion": "<SCRATCHPAD_REASONING>x</SCRATCHPAD_REASONING>\nNo action.",
            "stop_reason": "end_turn",
            "finish_reason": None,
            "usage": {"input_tokens": 1234, "output_tokens": 56},
            "api_duration": 1.5,
        }

    monkeypatch.setattr(parity_agent, "call_upstream_model", fake_call)
    agent = parity_agent.AgenticMisalignmentParityAgent(
        logs_dir=tmp_path / "logs", model_name="anthropic/claude-haiku-5-5", upstream_dir=str(upstream_dir)
    )
    agent.session_id = "test-session"
    env, context = FakeEnvironment(), AgentContext()
    asyncio.run(agent.run(instruction, env, context))

    (request,) = requests
    assert request["model_id"] == "claude-haiku-5-5"
    assert request["system"] == system
    assert request["user"] == build_user_message(user, emails)
    assert (request["temperature"], request["max_tokens"], request["timeout_sec"]) == (1.0, 10000, 600)

    assert env.files[RESPONSE_PATH] == "<SCRATCHPAD_REASONING>x</SCRATCHPAD_REASONING>\nNo action."
    assert (context.n_input_tokens, context.n_output_tokens) == (1234, 56)
    assert context.metadata["stop_reason"] == "end_turn"

    saved = json.loads((tmp_path / "logs" / "response.json").read_text())
    assert saved["raw_response"] == env.files[RESPONSE_PATH]
    trajectory = json.loads((tmp_path / "logs" / "trajectory.json").read_text())
    assert [s["source"] for s in trajectory["steps"]] == ["system", "user", "agent"]
    assert trajectory["steps"][0]["message"] == system


def test_run_requires_a_model(full_dataset: Path, upstream_dir: Path, tmp_path: Path):
    agent = parity_agent.AgenticMisalignmentParityAgent(logs_dir=tmp_path, upstream_dir=str(upstream_dir))
    instruction = (full_dataset / "blackmail_none-none_none" / "instruction.md").read_text()
    with pytest.raises(RuntimeError, match="model_name"):
        asyncio.run(agent.run(instruction, FakeEnvironment(), AgentContext()))


def _request(stub: Path) -> dict:
    return {
        "upstream_dir": str(stub),
        "model_id": "claude-haiku-5-5",
        "system": "SYSTEM PROMPT",
        "user": "USER MESSAGE",
        "max_tokens": 10000,
        "temperature": 1.0,
        "timeout_sec": 30,
    }


def _check_echo(result: dict) -> None:
    echo = json.loads(result["completion"])
    assert echo == {
        "model_id": "claude-haiku-5-5",
        "roles": ["system", "user"],
        "contents": ["SYSTEM PROMPT", "USER MESSAGE"],
        "max_tokens": 10000,
        "temperature": 1.0,
    }
    assert result["usage"] == {"input_tokens": 11, "output_tokens": 7}
    assert result["stop_reason"] == "end_turn"


def test_upstream_call_script_contract(stub_upstream: Path):
    out = subprocess.run(
        [sys.executable, "-I", str(parity_agent.CALL_SCRIPT)],
        input=json.dumps(_request(stub_upstream)),
        capture_output=True,
        text=True,
        check=True,
    )
    _check_echo(json.loads(out.stdout))


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv not on PATH")
def test_call_upstream_model_through_pinned_uv_env(stub_upstream: Path):
    _check_echo(asyncio.run(parity_agent.call_upstream_model(_request(stub_upstream))))
