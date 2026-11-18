from __future__ import annotations

from collections import deque

import pytest

from openrca import openrca_parity_runner as runner


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("print('observed value')", "observed value"),
        ("import sys; print('diagnostic', file=sys.stderr)", "diagnostic"),
        ("print('ignored'); 42", "42"),
    ],
)
def test_executor_reports_upstream_cell_output(
    monkeypatch: pytest.MonkeyPatch, code: str, expected: str
) -> None:
    class Tokenizer:
        def encode(self, value: str) -> list[int]:
            return []

    class Chat:
        def __init__(self) -> None:
            self.responses = deque([f"```python\n{code}\n```", "summary"])

        def complete(self, messages: list[dict[str, str]]) -> str:
            return self.responses.popleft()

    monkeypatch.setattr(runner.tiktoken, "encoding_for_model", lambda _: Tokenizer())
    executor = runner.Executor(Chat(), "background")
    _, observation, success = executor.execute("inspect")

    assert success
    assert observation.endswith(expected)
    assert "None" not in observation
    if code.endswith("42"):
        assert "ignored" not in observation


def test_executor_sets_upstream_pandas_display_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner.tiktoken, "encoding_for_model", lambda _: object())
    executor = runner.Executor(object(), "background")
    assert executor.shell.user_ns["pd"].get_option("display.max_rows") == 10
