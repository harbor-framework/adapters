from __future__ import annotations

import pytest

from openrca.upstream_runtime.bridge import SandboxedKernel, SandboxTerminatedError


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("print('observed value')", "observed value\n"),
        ("import sys; print('diagnostic', file=sys.stderr)", "diagnostic\n"),
        ("print('ignored'); 42", "42"),
    ],
)
def test_upstream_worker_cell_output(code: str, expected: str) -> None:
    kernel = SandboxedKernel()
    try:
        result = kernel.run_cell(code)
        assert result.success
        assert result.result == expected
    finally:
        kernel.close()


def test_worker_state_and_errors() -> None:
    kernel = SandboxedKernel()
    try:
        assert kernel.run_cell("value = 42").success
        assert kernel.run_cell("value").result == "42"
        assert kernel.run_cell('pd.get_option("display.max_rows")').result == "10"
        result = kernel.run_cell("def broken(:\n    pass")
        assert not result.success
        assert "SyntaxError" in result.error
    finally:
        kernel.close()


def test_timeout_terminates_worker() -> None:
    kernel = SandboxedKernel(timeout=0.1)
    process = kernel._process
    with pytest.raises(SandboxTerminatedError, match="timed out"):
        kernel.run_cell("while True: pass")
    assert kernel.closed
    assert process.poll() is not None
    kernel.close()


def test_worker_does_not_inherit_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-secret")
    kernel = SandboxedKernel()
    try:
        result = kernel.run_cell('import os; "OPENAI_API_KEY" in os.environ')
        assert result.success
        assert result.result == "False"
    finally:
        kernel.close()
