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
        model = "test-model"
        input_tokens = 0
        output_tokens = 0

        def __init__(self) -> None:
            self.responses: list[str | Exception] = []
            self.calls: list[list[dict[str, str]]] = []

        def complete(self, prompt: list[dict[str, str]]) -> str:
            self.calls.append(copy.deepcopy(prompt))
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

    chat = FakeChat()
    monkeypatch.setattr(runner, "ChatClient", lambda **_: chat)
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


def test_chat_client_retries_rate_limit_without_changing_request(monkeypatch) -> None:
    from types import SimpleNamespace

    calls = []
    sleeps = []

    def create(**kwargs):
        calls.append(copy.deepcopy(kwargs))
        raise RuntimeError("429 rate limit")

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(runner.time, "sleep", sleeps.append)
    monkeypatch.setattr(
        runner,
        "OpenAI",
        lambda **_: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        ),
    )
    client = runner.ChatClient("model", 0.3)
    assert client.complete([{"role": "user", "content": "hello"}]) is None
    assert len(calls) == 3
    assert calls[0] == calls[1] == calls[2]
    assert calls[0]["temperature"] == 0.3
    assert sleeps == [1, 1, 1]


def test_chat_client_does_not_retry_other_errors(monkeypatch) -> None:
    from types import SimpleNamespace

    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        raise RuntimeError("unsupported temperature")

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(
        runner,
        "OpenAI",
        lambda **_: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        ),
    )
    client = runner.ChatClient("model", 0.3)
    with pytest.raises(RuntimeError, match="unsupported temperature"):
        client.complete([])
    assert len(calls) == 1
