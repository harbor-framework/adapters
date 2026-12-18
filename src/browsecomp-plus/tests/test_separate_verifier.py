"""Offline checks for the separate grader boundary and submission contract."""

import os
import runpy
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml

from browsecomp_plus.adapter import BrowseCompPlusAdapter

TEMPLATE = BrowseCompPlusAdapter.TEMPLATE_DIR


def test_deepseek_control_disables_thinking_and_retries(monkeypatch, capsys):
    openai = pytest.importorskip("openai")
    request = Mock(
        return_value=SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="correct: no"))],
            usage=SimpleNamespace(prompt_tokens=123, completion_tokens=17),
        )
    )
    client = Mock(
        return_value=SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=request))
        )
    )
    monkeypatch.setattr(openai, "OpenAI", client)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-judge-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.deepseek.com")
    monkeypatch.setenv("JUDGE_MODEL", "deepseek-flash")
    monkeypatch.setenv("JUDGE_SINGLE_REQUEST", "1")
    grade = runpy.run_path(str(TEMPLATE / "tests/test_outputs.py"))["run_judge"]

    assert grade("Synthetic question", "wrong", "right")["correct"] is False
    assert client.call_args.kwargs["max_retries"] == 0
    assert request.call_args.kwargs["max_tokens"] == 256
    assert request.call_args.kwargs["extra_body"] == {"thinking": {"type": "disabled"}}
    assert "Judge token usage: 123 input, 17 output" in capsys.readouterr().out

    request.reset_mock(side_effect=True)
    request.side_effect = RuntimeError("synthetic network error")
    assert grade("Synthetic question", "wrong", "right")["correct"] is False
    assert request.call_count == 1


def test_verifier_environment_has_its_own_build_and_only_submission_artifact():
    config = tomllib.loads((TEMPLATE / "task.toml").read_text())
    assert config["artifacts"] == [
        {"source": "/app/prediction.txt", "destination": "prediction.txt"}
    ]
    verifier = config["verifier"]
    assert verifier["environment_mode"] == "separate"
    assert verifier["environment"]["network_mode"] == "public"
    assert verifier["environment"]["cpus"] == 1
    assert verifier["environment"]["memory_mb"] == 1024
    assert "docker_image" not in verifier["environment"]
    assert (
        "COPY test.sh test_outputs.py config.json /tests/"
        in (TEMPLATE / "tests/Dockerfile").read_text()
    )


def test_latest_harbor_parses_submission_and_separate_environment_contract():
    harbor_config = pytest.importorskip("harbor.models.task.config")
    config = harbor_config.TaskConfig.model_validate_toml(
        (TEMPLATE / "task.toml")
        .read_text()
        .replace("__TASK_NAME__", "texttron/browsecomp-plus-synthetic-fixture")
    )
    assert config.verifier.environment_mode.value == "separate"
    assert config.verifier.environment.network_mode.value == "public"
    assert config.verifier.environment.docker_image is None
    assert len(config.artifacts) == 1
    assert config.artifacts[0].source == "/app/prediction.txt"
    assert config.artifacts[0].destination == "prediction.txt"


def test_judge_environment_is_not_forwarded_into_agent_compose():
    config = tomllib.loads((TEMPLATE / "task.toml").read_text())
    assert config["verifier"]["env"] == {
        "OPENAI_API_KEY": "${BROWSECOMP_JUDGE_API_KEY:-}",
        "OPENAI_BASE_URL": "${BROWSECOMP_JUDGE_BASE_URL:-https://api.openai.com/v1}",
        "JUDGE_MODEL": "${BROWSECOMP_JUDGE_MODEL:-gpt-5-mini}",
    }
    compose_text = (TEMPLATE / "environment/docker-compose.yaml").read_text()
    compose = yaml.safe_load(compose_text)
    agent_env = compose["services"]["main"]["environment"]
    assert not any("API_KEY=" in entry for entry in agent_env)
    assert not any("JUDGE_MODEL=" in entry for entry in agent_env)
    assert "BROWSECOMP_JUDGE" not in compose_text
    assert "HOST_VERIFIER_LOGS_PATH" not in compose_text
    # Harbor 0.28 owns log mounts; its Compose env no longer defines these names.
    assert "HOST_AGENT_LOGS_PATH" not in compose_text
    assert "ENV_AGENT_LOGS_PATH" not in compose_text
    verifier_compose = yaml.safe_load(
        (TEMPLATE / "tests/docker-compose.yaml").read_text()
    )
    assert verifier_compose["services"]["main"]["network_mode"] == "bridge"
    assert "volumes" not in verifier_compose["services"]["main"]
    agent_image = (TEMPLATE / "environment/Dockerfile").read_text()
    assert "COPY . " not in agent_image
    assert "config.json" not in agent_image
    assert "test_outputs.py" not in agent_image


@pytest.fixture
def sandbox(tmp_path):
    """Translate only absolute container paths for an offline shell regression."""
    app = tmp_path / "app"
    tests = tmp_path / "tests"
    logs = tmp_path / "logs/verifier"
    for directory in (app, tests, logs):
        directory.mkdir(parents=True)
    replacements = {
        "/app/prediction.txt": str(app / "prediction.txt"),
        "/tests/test_outputs.py": str(tests / "test_outputs.py"),
        "/tests/config.json": str(tests / "config.json"),
        "/logs/verifier": str(logs),
    }
    for name in ("test.sh", "test_outputs.py"):
        content = (TEMPLATE / "tests" / name).read_text()
        for source, target in replacements.items():
            content = content.replace(source, target)
        (tests / name).write_text(content)
    (tests / "config.json").write_text(
        '{"query":"Synthetic test question?", "answer":"SYNTHETIC_SENTINEL_5849"}'
    )
    # A prior reward must never make a missing/rejected submission pass.
    (logs / "reward.txt").write_text("1")
    return app, tests, logs


def run_offline_grader(tests: Path):
    env = os.environ.copy()
    env.pop("OPENAI_API_KEY", None)
    env.pop("OPENAI_BASE_URL", None)
    env.pop("JUDGE_MODEL", None)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    return subprocess.run(
        ["bash", str(tests / "test.sh")],
        cwd=tests.parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )


@pytest.mark.parametrize(
    ("prediction", "expected"),
    [("SYNTHETIC_SENTINEL_5849", "1"), ("DELIBERATELY_WRONG_FIXTURE", "0")],
)
def test_submission_is_graded_by_unchanged_scoring_without_network(
    sandbox, prediction, expected
):
    app, tests, logs = sandbox
    (app / "prediction.txt").write_text(prediction)
    result = run_offline_grader(tests)
    assert (logs / "reward.txt").read_text().strip() == expected
    assert (logs / "metrics.json").is_file()
    assert "Judge Result:" in result.stdout


def test_missing_prediction_cannot_reuse_prior_reward_or_agent_answer(sandbox):
    _, tests, logs = sandbox
    agent_logs = tests.parent / "logs/agent"
    agent_logs.mkdir()
    (agent_logs / "answer.txt").write_text("SYNTHETIC_SENTINEL_5849")
    result = run_offline_grader(tests)
    assert (logs / "reward.txt").read_text().strip() == "0"
    assert not (logs / "metrics.json").exists()
    assert "regular submission file" in result.stdout


def test_prediction_symlink_is_rejected_before_grading(sandbox):
    app, tests, logs = sandbox
    reference = tests / "reference.txt"
    reference.write_text("SYNTHETIC_SENTINEL_5849")
    (app / "prediction.txt").symlink_to(reference)
    result = run_offline_grader(tests)
    assert (logs / "reward.txt").read_text().strip() == "0"
    assert not (logs / "metrics.json").exists()
    assert "regular submission file" in result.stdout
