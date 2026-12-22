"""Offline verifier transport tests. Never construct a Daytona client."""

import asyncio
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from inferencebench import daytona_oracle as oracle

TASK = "inferencebench-a-mistral-7b-21-1337"
KEY = "fixture-only-credential"
GATEWAY = "https://gateway.invalid"


@pytest.fixture
def verifier(monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    process = SimpleNamespace(
        execute_session_command=AsyncMock(return_value=SimpleNamespace(cmd_id="command")),
        send_session_command_input=AsyncMock(),
    )

    class Environment:
        session_id = "trial__verifier__main"
        supports_echo_control = True

        async def _sandbox_exec(self, command, env, **kwargs):
            request = SimpleNamespace(command=command, suppress_input_echo=False)
            request.to_dict = lambda: (
                {"suppressInputEcho": request.suppress_input_echo} if self.supports_echo_control else {}
            )
            return await process.execute_session_command("session", request, timeout=kwargs["timeout_sec"])

    labels = {
        "harbor.managed": "true",
        "ib_graded": "job",
        "harbor.environment_name": TASK,
        "harbor.session_id": Environment.session_id,
    }
    instance = Environment()
    instance._sandbox = SimpleNamespace(labels=labels, process=process)
    env = {
        "ANTHROPIC_API_KEY": "",
        "ANTHROPIC_BASE_URL": GATEWAY,
        "INFERENCE_BENCH_JUDGE": "required",
    }
    start, execute = process.execute_session_command, Environment._sandbox_exec
    with oracle.verifier_stdin(Environment, TASK, "job", GATEWAY, KEY):
        yield instance, process, env
    assert Environment._sandbox_exec is execute and process.execute_session_command is start


def test_only_selected_verifier_gets_hidden_input(verifier):
    instance, process, env = verifier
    asyncio.run(instance._sandbox_exec("chmod +x /tests/test.sh"))
    process.send_session_command_input.assert_not_called()
    asyncio.run(instance._sandbox_exec(oracle.VERIFY, env=env, timeout_sec=600, user="root"))
    start = process.execute_session_command.call_args
    assert start.kwargs["timeout"] == 600
    assert start.args[1].suppress_input_echo and KEY not in start.args[1].command
    assert start.args[1].command == oracle.READ_KEY + oracle.VERIFY
    process.send_session_command_input.assert_awaited_once_with(
        "session", "command", KEY + "\n", request_timeout=30
    )
    assert env["ANTHROPIC_API_KEY"] == ""


@pytest.mark.parametrize(
    "change",
    ["task", "session", "job", "user", "command", "key", "oauth", "gateway", "off"],
)
def test_no_fallback_for_unexpected_verifier(verifier, change):
    instance, process, env = verifier
    if change == "task":
        instance._sandbox.labels["harbor.environment_name"] = "another"
    if change == "session":
        instance._sandbox.labels["harbor.session_id"] = instance.session_id = "trial__env"
    if change == "job":
        instance._sandbox.labels["ib_graded"] = "another"
    if change == "key":
        env["ANTHROPIC_API_KEY"] = KEY
    if change == "oauth":
        env["CLAUDE_CODE_OAUTH_TOKEN"] = "fixture"
    if change == "gateway":
        env["ANTHROPIC_BASE_URL"] = "https://another.invalid"
    if change == "off":
        env["INFERENCE_BENCH_JUDGE"] = "off"
    command = oracle.VERIFY + (" && true" if change == "command" else "")
    with pytest.raises(RuntimeError, match="Refusing") as exc:
        asyncio.run(instance._sandbox_exec(command, env=env, user="agent" if change == "user" else "root"))
    assert KEY not in str(exc.value)
    process.execute_session_command.assert_not_called()
    process.send_session_command_input.assert_not_called()


def test_missing_echo_support_stops_before_session_start(verifier):
    instance, process, env = verifier
    instance.supports_echo_control = False
    with pytest.raises(RuntimeError, match="hidden input"):
        asyncio.run(instance._sandbox_exec(oracle.VERIFY, env=env))
    process.execute_session_command.assert_not_called()
    process.send_session_command_input.assert_not_called()


def test_missing_command_or_failed_transport_never_retries_with_argv(verifier):
    instance, process, env = verifier
    process.execute_session_command.return_value.cmd_id = None
    with pytest.raises(RuntimeError, match="command ID"):
        asyncio.run(instance._sandbox_exec(oracle.VERIFY, env=env))
    process.send_session_command_input.assert_not_called()
    process.execute_session_command.return_value.cmd_id = "id"
    process.send_session_command_input.side_effect = ValueError(KEY)
    with pytest.raises(RuntimeError, match="transport failed") as exc:
        asyncio.run(instance._sandbox_exec(oracle.VERIFY, env=env))
    assert KEY not in str(exc.value) and exc.value.__suppress_context__
    assert process.execute_session_command.await_count == 2


def test_verifier_shell_exports_only_a_nonempty_line_and_closes_input():
    command = oracle.READ_KEY + """bash -c 'test -n "$ANTHROPIC_API_KEY" && ! read -r further'"""
    for data, expected in (("fixture\nextra\n", 0), ("\n", 125), ("", 126)):
        result = subprocess.run(
            ["bash", "-c", command],
            check=False,
            input=data,
            capture_output=True,
            text=True,
        )
        assert result.returncode == expected and not result.stdout and not result.stderr


def test_launcher_requires_explicit_single_task_and_execution(monkeypatch, capsys):
    launch = Mock()
    monkeypatch.setattr(oracle, "launch", launch)
    monkeypatch.setattr(sys, "argv", ["oracle", TASK])
    oracle.main()
    assert "--execute" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["oracle", "inferencebench-*", "--execute"])
    with pytest.raises(SystemExit):
        oracle.main()
    launch.assert_not_called()


@pytest.mark.parametrize("bad", ["", "first\nsecond", "a" * 1024])
def test_invalid_credential_never_reaches_harbor(monkeypatch, bad):
    monkeypatch.setenv("ANTHROPIC_API_KEY", bad)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "0")
    with pytest.raises(ValueError, match="single-line"):
        oracle.launch(TASK, "job")


@pytest.mark.parametrize("token", [None, "fixture-download"])
def test_host_key_removed_before_harbor_resolves_task(monkeypatch, token):
    monkeypatch.setenv("HF_TOKEN", token or "")
    if token is None:
        monkeypatch.delenv("HF_TOKEN")
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", GATEWAY)
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "0")
    monkeypatch.setattr(
        oracle,
        "version",
        {"harbor": oracle.HARBOR_VERSION, "daytona": oracle.DAYTONA_VERSION}.get,
    )

    def check():
        assert "ANTHROPIC_API_KEY" not in os.environ
        assert os.environ["HF_TOKEN"] == (token or "")
        assert "--yes" in sys.argv and "fixture-download" not in str(sys.argv)
        assert os.environ["PYTHON_DOTENV_DISABLED"] == "1"
        assert sys.argv[sys.argv.index("-i") + 1] == TASK
        assert "INFERENCE_BENCH_JUDGE=required" in sys.argv
        assert KEY not in str(sys.argv)

    app = Mock(side_effect=check)
    environment = SimpleNamespace(DaytonaEnvironment=SimpleNamespace(_sandbox_exec=Mock()))
    monkeypatch.setitem(sys.modules, "harbor.cli.main", SimpleNamespace(app=app))
    monkeypatch.setitem(sys.modules, "harbor.environments.daytona.environment", environment)
    oracle.launch(TASK, "job")
    app.assert_called_once()
