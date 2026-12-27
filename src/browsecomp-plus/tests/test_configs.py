"""Reference jobs must use supported Harbor fields instead of ignored legacy keys."""

from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

job_module = pytest.importorskip("harbor.models.job.config")
JobConfig = job_module.JobConfig
ADAPTER_ROOT = Path(__file__).resolve().parents[1]
TASK_TEMPLATE = ADAPTER_ROOT / "src/browsecomp_plus/task-template"


@pytest.mark.parametrize("filename", ["run_browsecomp_plus.yaml", "run_parity.yaml"])
def test_reference_configs_use_supported_fields_and_concurrency(filename: str) -> None:
    data = yaml.safe_load((ADAPTER_ROOT / filename).read_text())
    assert not set(data).difference(JobConfig.model_fields)
    config = JobConfig.model_validate(data)
    assert config.n_concurrent_trials == 2
    assert config.n_samples == 1
    if filename == "run_browsecomp_plus.yaml":
        assert config.agents[0].name == "oracle"
    else:
        assert config.agents[0].import_path == (
            "browsecomp_plus.deep_research_agent:DeepResearchAgent"
        )
        assert config.agents[0].model_name == "gpt-6.1-terra"
        assert config.agents[0].kwargs["max_turns"] == 30


@pytest.mark.parametrize(
    ("filename", "mode", "hosts"),
    [
        ("run_browsecomp_plus.yaml", "no-network", []),
        ("run_parity.yaml", "allowlist", ["api.openai.com"]),
    ],
)
def test_reference_configs_resolve_agent_phase_network_policy(filename, mode, hosts):
    from harbor.models.task.config import TaskConfig
    from harbor.models.task.verifier_mode import resolve_task_verifier_mode
    from harbor.trial.network_policy import resolve_trial_network_plan

    config = JobConfig.model_validate(
        yaml.safe_load((ADAPTER_ROOT / filename).read_text())
    )
    task_toml = (TASK_TEMPLATE / "task.toml").read_text()
    task = TaskConfig.model_validate_toml(
        task_toml.replace("__TASK_NAME__", "texttron/browsecomp-plus-1")
    )
    plan = resolve_trial_network_plan(
        task,
        config.agents[0],
        config.environment,
        config.verifier,
        None,
        verifier_mode=resolve_task_verifier_mode(task),
    )
    assert plan.agent_env_baseline.network_mode == "public"
    assert plan.agent_phase.network_mode == mode
    assert plan.agent_phase.allowed_hosts == hosts
    assert plan.verifier_env_baseline is not None
    assert not plan.notices


def test_agent_compose_uses_harbor_network_and_read_only_local_index():
    compose_file = TASK_TEMPLATE / "environment/docker-compose.yaml"
    main = yaml.safe_load(compose_file.read_text())["services"]["main"]
    assert "network_mode" not in main
    assert "networks" not in main
    assert "../../indices:/app/indices:ro" in main["volumes"]


def test_oracle_config_resolves_without_model_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from harbor.utils.env import resolve_env_vars

    monkeypatch.delenv("BROWSECOMP_JUDGE_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("BROWSECOMP_JUDGE_BASE_URL", raising=False)
    monkeypatch.delenv("BROWSECOMP_JUDGE_MODEL", raising=False)
    data = yaml.safe_load((ADAPTER_ROOT / "run_browsecomp_plus.yaml").read_text())
    config = JobConfig.model_validate(data)
    resolved = resolve_env_vars(config.verifier.env)
    assert resolved["OPENAI_API_KEY"] == ""
    assert resolved["OPENAI_BASE_URL"] == "https://api.openai.com/v1"
    assert resolved["JUDGE_MODEL"] == "gpt-6.1-terra"


def test_parity_config_defaults_only_url_and_requires_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from harbor.utils.env import resolve_env_vars

    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("BROWSECOMP_JUDGE_BASE_URL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-key")
    monkeypatch.setenv("BROWSECOMP_JUDGE_API_KEY", "synthetic-test-key")
    data = yaml.safe_load((ADAPTER_ROOT / "run_parity.yaml").read_text())
    config = JobConfig.model_validate(data)
    solver_url = resolve_env_vars(config.agents[0].env)["OPENAI_BASE_URL"]
    assert config.agents[0].extra_allowed_hosts == [urlsplit(solver_url).hostname]
    for env in (config.agents[0].env, config.verifier.env):
        resolved = resolve_env_vars(env)
        assert resolved["OPENAI_BASE_URL"] == "https://api.openai.com/v1"
        assert resolved["OPENAI_API_KEY"] == "synthetic-test-key"
    monkeypatch.delenv("BROWSECOMP_JUDGE_API_KEY")
    with pytest.raises(ValueError, match="BROWSECOMP_JUDGE_API_KEY"):
        resolve_env_vars(config.verifier.env)
