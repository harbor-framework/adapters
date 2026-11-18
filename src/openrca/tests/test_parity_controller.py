from __future__ import annotations

import argparse
import copy
from pathlib import Path

import pytest

from openrca import openrca_parity_runner as runner


@pytest.fixture
def controller(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    instruction = tmp_path / "instruction.md"
    instruction.write_text("## System\nBank\n\n## Task\nDiagnose.\n")
    monkeypatch.setattr(runner, "_prepare_upstream_compat_paths", lambda _: None)

    class FakeChat:
        def __init__(self, model: str, temperature: float) -> None:
            self.model = model
            self.input_tokens = 0
            self.output_tokens = 0
            self.responses: list[str | Exception] = []
            self.calls: list[list[dict[str, str]]] = []

        def complete(self, prompt: list[dict[str, str]]) -> str:
            self.calls.append(copy.deepcopy(prompt))
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

    chat = FakeChat("test-model", 0.0)
    monkeypatch.setattr(runner, "ChatClient", lambda **_: chat)

    class FakeExecutor:
        def __init__(self, chat: FakeChat, task_background: str) -> None:
            pass

        def execute(self, instruction: str) -> tuple[str, str, bool]:
            return "code", "observation", True

    monkeypatch.setattr(runner, "Executor", FakeExecutor)
    args = argparse.Namespace(
        instruction_file=str(instruction),
        model="test-model",
        temperature=0.0,
        max_steps=2,
        output=str(tmp_path / "answer.txt"),
        logs_dir=str(tmp_path / "logs"),
    )
    return args, chat


def test_recovers_from_model_error_with_upstream_observation(controller) -> None:
    args, chat = controller
    chat.responses = [
        RuntimeError("temporary failure"),
        '{"analysis": "done", "instruction": "done", "completed": "True"}',
        '{"1": {"root cause component": "Mysql01"}}',
    ]

    result = runner.run_agent(args)

    assert result["status"] == "completed"
    assert chat.calls[1][-2]["content"] == (
        "temporary failure\nPlease provide your analysis in requested JSON format."
    )


def test_max_steps_replaces_last_observation_with_final_prompt(controller) -> None:
    args, chat = controller
    args.max_steps = 1
    chat.responses = [
        '{"analysis": "work", "instruction": "inspect", "completed": "False"}',
        '{"1": {"root cause component": "Mysql01"}}',
    ]

    result = runner.run_agent(args)

    assert result["status"] == "max_steps_reached"
    assert chat.calls[-1][-1]["content"].startswith("Now, the maximum steps")
    assert chat.calls[-1][-2]["role"] == "assistant"
    assert "observation" not in [message["content"] for message in chat.calls[-1]]


def test_recovers_from_executor_error(
    controller, monkeypatch: pytest.MonkeyPatch
) -> None:
    args, chat = controller
    chat.responses = [
        '{"analysis": "work", "instruction": "inspect", "completed": "False"}',
        '{"analysis": "done", "instruction": "done", "completed": "True"}',
        '{"1": {"root cause component": "Mysql01"}}',
    ]

    class FailingExecutor:
        def __init__(self, chat, task_background: str) -> None:
            pass

        def execute(self, instruction: str) -> tuple[str, str, bool]:
            raise ValueError("invalid data")

    monkeypatch.setattr(runner, "Executor", FailingExecutor)
    result = runner.run_agent(args)

    assert result["status"] == "completed"
    assert "invalid data" in chat.calls[1][-2]["content"]


def test_context_limit_returns_without_requesting_summary(controller) -> None:
    args, chat = controller
    chat.responses = [RuntimeError("context_length_exceeded")]

    result = runner.run_agent(args)

    assert result["status"] == "context_length_exceeded"
    assert result["answer"] == "Token length exceeds. No root cause found."
    assert len(chat.calls) == 1


def test_external_timeout_propagates(controller) -> None:
    args, chat = controller
    chat.responses = [TimeoutError("timeout")]
    with pytest.raises(TimeoutError):
        runner.run_agent(args)
    assert not Path(args.output).exists()
