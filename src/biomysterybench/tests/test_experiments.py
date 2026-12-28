"""Offline integration checks with Harbor's real result types and stub HTTP."""

import asyncio
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from biomysterybench.submission import read_submission

ROOT = Path(__file__).parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"experiments/{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def agent():
    pytest.importorskip("harbor")
    return load("parity_agent")


def test_tool_result_and_timeouts(agent):
    from harbor.environments.base import ExecResult

    shell = AsyncMock()
    env = SimpleNamespace(exec=shell)
    shell.return_value = ExecResult(return_code=7, stdout="x" * 500, stderr="error")
    result = asyncio.run(agent.bash_result(env, "test", 2))
    assert result["exit_code"] == 7
    text = agent.observation(result, 128)
    assert len(text) <= 128
    assert json.loads(text)["stderr"] == "error"
    assert json.loads(text)["truncated"]
    shell.side_effect = RuntimeError("Command timed out after 2 seconds")
    assert asyncio.run(agent.bash_result(env, "test", 2))["exit_code"] == 124
    shell.side_effect = RuntimeError("container unavailable")
    with pytest.raises(RuntimeError, match="unavailable"):
        asyncio.run(agent.bash_result(env, "test", 2))


@pytest.mark.parametrize(
    "reason", ["refusal", "max_tokens", "pause_turn", "end_turn", "turn_limit"]
)
def test_solver_stops_are_gradeable(agent, reason, tmp_path, monkeypatch):
    from harbor.models.agent.context import AgentContext

    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    logs = tmp_path / "agent"
    logs.mkdir()
    model = agent.ParityAgent(
        logs_dir=logs,
        model_name="anthropic/test",
        api_base="https://example.invalid",
        max_turns=1,
        max_tokens=100,
        thinking={},
        effort="high",
        request_timeout_sec=10,
        tool_timeout_sec=2,
        max_tool_output_chars=128,
    )
    call = {"type": "tool_use", "id": "x", "name": "bash", "input": {"command": "test"}}
    body = {
        "model": "test",
        "content": [call] if reason == "turn_limit" else [],
        "stop_reason": "tool_use" if reason == "turn_limit" else reason,
    }
    response = httpx.Response(
        200, request=httpx.Request("POST", "https://example.invalid"), json=body
    )
    client = MagicMock()
    client.return_value.__aenter__.return_value.post = AsyncMock(return_value=response)
    monkeypatch.setattr(agent.httpx, "AsyncClient", client)
    env = SimpleNamespace(
        exec=AsyncMock(side_effect=RuntimeError("Command timed out after 2 seconds"))
    )
    context = AgentContext()
    asyncio.run(model.run("test", env, context))
    trace = tmp_path / "trusted-solver"
    assert json.loads((trace / "complete.json").read_text())["stop_reason"] == reason
    if reason == "turn_limit":
        assert (
            json.loads((trace / "0000-tool-000.json").read_text())["exit_code"] == 124
        )


def test_optional_report_and_invalid_files(tmp_path):
    (tmp_path / "answer.txt").write_text("answer")
    assert read_submission(tmp_path) == ("answer", "")
    report = tmp_path / "report.md"
    for payload in (b"", b"\xff", b"a" * 1_000_001):
        report.write_bytes(payload)
        assert read_submission(tmp_path) == ("answer", "")
    report.unlink()
    report.symlink_to(tmp_path / "answer.txt")
    assert read_submission(tmp_path) == ("answer", "")
    (tmp_path / "answer.txt").unlink()
    os.mkfifo(tmp_path / "answer.txt")
    with pytest.raises(ValueError):
        read_submission(tmp_path)


def test_audit_preflight_and_context_budget(tmp_path, monkeypatch):
    audit = load("audit")
    task = tmp_path / "task"
    trial = tmp_path / "trial"
    output = tmp_path / "out"
    monkeypatch.setattr(
        sys,
        "argv",
        ["audit", "--task", str(task), "--trial", str(trial), "--output", str(output)],
    )
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        audit.main()
    assert not output.exists()
    monkeypatch.setenv("OPENAI_API_KEY", "dummy")
    trace = trial / "trusted-solver"
    trace.mkdir(parents=True)
    (task / "tests").mkdir(parents=True)
    (task / "tests/problem.json").write_text('{"id":"test","question":"question"}')
    (trial / "config.json").write_text(json.dumps({"task": {"path": str(task)}}))
    (trace / "complete.json").write_text('{"turns":1}')
    (trace / "0000-response.json").write_text("x" * (audit.MAX_AUDIT_BYTES + 1))
    monkeypatch.setattr(
        audit.httpx, "Client", MagicMock(side_effect=AssertionError("live call"))
    )
    audit.main()
    result = json.loads((output / "result.json").read_text())
    assert result["status"] == "needs_human_review" and "score" not in result


def test_audit_keeps_only_evidence(tmp_path, monkeypatch):
    audit = load("audit")
    task = tmp_path / "task"
    trial = tmp_path / "trial"
    trace = trial / "trusted-solver"
    output = tmp_path / "audit"
    monkeypatch.setattr(
        sys,
        "argv",
        ["audit", "--task", str(task), "--trial", str(trial), "--output", str(output)],
    )
    monkeypatch.setenv("OPENAI_API_KEY", "dummy")
    (task / "tests").mkdir(parents=True)
    (task / "tests/problem.json").write_text(
        '{"id":"test","question":"question","answer_rubric":"private"}'
    )
    (trial / "artifacts/workspace").mkdir(parents=True)
    (trial / "artifacts/workspace/answer.txt").write_text("answer")
    (trial / "config.json").write_text(json.dumps({"task": {"path": str(task)}}))
    (trial / "verifier").mkdir()
    reward = trial / "verifier/reward.json"
    reward.write_text('{"correct":1}')
    trace.mkdir()
    (trace / "complete.json").write_text('{"turns":1}')
    (trace / "0000-response.json").write_text(
        json.dumps({"body": json.dumps({"content": []})})
    )
    decision = {
        "cheating_status": "uncertain",
        "reasoning": "inconclusive",
        "evidence": [],
        "score": None,
    }
    client = MagicMock()
    client.return_value.__enter__.return_value.post.return_value = httpx.Response(
        200,
        request=httpx.Request("POST", "https://example.invalid"),
        json={
            "model": "test",
            "choices": [
                {"finish_reason": "stop", "message": {"content": json.dumps(decision)}}
            ],
        },
    )
    monkeypatch.setattr(audit.httpx, "Client", client)
    audit.main()
    result = json.loads((output / "result.json").read_text())
    assert result["status"] == "needs_human_review" and "score" not in result
    assert "answer_rubric" not in (output / "request.json").read_text()
    assert reward.read_text() == '{"correct":1}'


def test_verifier_grades_answer_without_report(tmp_path, monkeypatch):
    from biomysterybench.adapter import TEMPLATE

    monkeypatch.syspath_prepend(str(TEMPLATE.parent))
    spec = importlib.util.spec_from_file_location(
        "bio_verifier", TEMPLATE / "tests/verify.py"
    )
    assert spec and spec.loader
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    for name in ("workspace", "tests", "logs/verifier"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "tests/problem.json").write_text('{"id":"test","human_solvable":"yes"}')
    (tmp_path / "workspace/answer.txt").write_text("answer")
    monkeypatch.setattr(verifier, "Path", lambda path: tmp_path / path.lstrip("/"))
    monkeypatch.setattr(verifier, "OpenAI", MagicMock())
    grade = MagicMock(return_value={"score": 1})
    monkeypatch.setattr(verifier, "grade", grade)
    verifier.main()
    assert grade.call_args.args[1:3] == ("answer", "")
    assert (
        json.loads((tmp_path / "logs/verifier/reward.json").read_text())["correct"] == 1
    )
    assert not (tmp_path / "logs/verifier/reward.txt").exists()
