"""Offline parity launches. Only the local /tmp staging fixture runs a shell."""

import json
import os
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from inferencebench import parity, run_parity


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for key in list(os.environ):
        if (
            key.startswith(("CLAUDE_", "ANTHROPIC_", "APPTAINERENV_", "SINGULARITYENV_", "INFERENCE_BENCH_"))
            or key in ("MAX_THINKING_TOKENS", "AWS_BEARER_TOKEN_BEDROCK")
        ):
            monkeypatch.delenv(key)
    alias = tmp_path / "scratch"
    alias.symlink_to(tmp_path)
    monkeypatch.setenv("TMPDIR", str(alias))
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture-key")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://endpoint.invalid/fixture")
    monkeypatch.setattr(run_parity, "prepared_checkout", lambda: tmp_path)
    for side in ("native", *parity.SCENARIOS):
        path = reference(tmp_path, side)
        path.parent.mkdir(parents=True)
        path.write_bytes(parity.QUALITY_REFERENCE.read_bytes())
    return tmp_path


def reference(root, side):
    base = root / "src/eval/inference" if side == "native" else (
        root / f"datasets/inferencebench-parity/inferencebench-{side}-mistral-7b-21-1337/environment/inference_eval"
    )
    return base / "baselines/quality" / parity.QUALITY_REFERENCE.name


@pytest.mark.parametrize("stage, side", [("sanity", "native"), ("sanity", "a"), ("1", "d"), ("stock", "b")])
@pytest.mark.parametrize("missing", [True, False])
def test_reference_must_match_before_either_launch(host, monkeypatch, stage, side, missing):
    assert parity.BASELINE_ACCURACY == 152 / 500
    path = reference(host, side)
    if missing:
        path.unlink()
    else:
        data = json.loads(path.read_text())
        data["datasets"]["mmlu_pro"][0]["accuracy"] = 128 / 500
        path.write_text(json.dumps(data))
    run_parity.launch_env(host, "sanity")
    launch = Mock()
    monkeypatch.setattr(subprocess, "run", launch)
    with pytest.raises(ValueError, match="PyTorch quality reference"):
        run_parity.run_round(stage, True)
    launch.assert_not_called()
    assert not (host / "results").exists()


def test_check_only_selected_registries(host):
    reference(host, "d").unlink()
    run_parity.check_references(host, "sanity")
    reference(host, "d").write_bytes(parity.QUALITY_REFERENCE.read_bytes())
    reference(host, "native").unlink()
    run_parity.check_references(host, "stock")


@pytest.mark.parametrize(
    "name",
    [
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS",
        "CLAUDE_CODE_MAX_TURNS",
        "CLAUDE_CODE_EFFORT_LEVEL",
        "CLAUDE_CODE_DISABLE_ADAPTIVE_THINKING",
        "MAX_THINKING_TOKENS",
        "AWS_BEARER_TOKEN_BEDROCK",
        "APPTAINERENV_AWS_BEARER_TOKEN_BEDROCK",
        "SINGULARITYENV_AWS_BEARER_TOKEN_BEDROCK",
        "INFERENCE_BENCH_QUALITY_BASELINE_REGISTRY",
        "APPTAINERENV_INFERENCE_BENCH_QUALITY_BASELINE_BACKEND",
        "SINGULARITYENV_INFERENCE_BENCH_QUALITY_MMLUPRO_SAMPLES_FILE",
        "INFERENCE_BENCH_SKIP_QUALITY",
        "INFERENCE_BENCH_SKIP_SPEED",
        "APPTAINERENV_INFERENCE_BENCH_MAX_MODEL_LEN",
        "SINGULARITYENV_INFERENCE_BENCH_LONGBENCH_N",
        "INFERENCE_BENCH_SERVER_WAIT_S",
        "INFERENCE_BENCH_FUTURE_OVERRIDE",
        "INFERENCE_BENCH_QUALITY_TAU",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "ANTHROPIC_AUTH_TOKEN",
        "APPTAINERENV_ANTHROPIC_BASE_URL",
        "SINGULARITYENV_CLAUDE_CODE_SUBAGENT_MODEL",
    ],
)
def test_unmatched_settings_stop_before_any_launch(host, monkeypatch, name):
    monkeypatch.setenv(name, "value-must-stay-private")
    launch = Mock()
    monkeypatch.setattr(subprocess, "run", launch)
    with pytest.raises(ValueError, match=name):
        run_parity.run_round("sanity", True)
    launch.assert_not_called()
    assert sorted((run_parity.AUDIT / "sanity.log").read_text().split()) == sorted(
        ["ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", name]
    )


def test_explicit_download_token_is_preserved_and_private(host, monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "fixture-download")
    settings = run_parity.launch_env(host, "sanity")
    assert settings["HF_TOKEN"] == run_parity.native_env(settings)["HF_TOKEN"] == "fixture-download"
    assert all("fixture-download" not in p.read_text() for p in run_parity.AUDIT.iterdir())


def test_gateway_and_auth_are_fixed(host, monkeypatch):
    with pytest.raises(ValueError, match="sanity"):
        run_parity.launch_env(host, "1")
    run_parity.launch_env(host, "sanity")
    oauth = host / "agents/claude_non_api/oauth_token"
    oauth.parent.mkdir(parents=True)
    oauth.write_text("fixture")
    with pytest.raises(ValueError, match="OAuth"):
        run_parity.launch_env(host, "2")
    oauth.unlink()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://other.invalid")
    with pytest.raises(ValueError, match="sanity"):
        run_parity.launch_env(host, "stock")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://user:pass@other.invalid")
    with pytest.raises(ValueError, match="HTTPS"):
        run_parity.launch_env(host, "sanity")


@pytest.mark.parametrize("stage, count", [("sanity", 1), ("1", 4), ("stock", 0)])
def test_launch_records_every_exit_before_returning(host, monkeypatch, capsys, stage, count):
    calls = []

    def fake(command, **kwargs):
        calls.append((command, kwargs.get("env")))
        return subprocess.CompletedProcess(
            command, 7 if command[0] == "bash" and command[2] == run_parity.TASKS[0] else 0
        )

    monkeypatch.setattr(subprocess, "run", fake)
    assert run_parity.run_round(stage, False) == 0 and not calls
    assert not run_parity.AUDIT.exists()
    run_parity.launch_env(host, "sanity")
    assert run_parity.run_round(stage, True) == int(bool(count))
    native = [(cmd, env) for cmd, env in calls if cmd[0] == "bash"]
    assert [cmd[2] for cmd, _ in native] == list(run_parity.TASKS[:count])
    harbor, env = calls[-1]
    assert harbor[0] == "uv" and f"harbor=={parity.HARBOR_VERSION}" in harbor
    assert "--yes" in harbor and env["HF_TOKEN"] == ""
    assert "HF_TOKEN" not in os.environ
    assert ("-i" in harbor) == (stage == "sanity")
    assert ("src/inferencebench/inferencebench_stock.yaml" in harbor) == (stage == "stock")
    assert env["PYTHON_DOTENV_DISABLED"] == "1" and env["UV_NO_ENV_FILE"] == "1"
    for cmd, settings in native:
        assert settings["HF_TOKEN"] == env["HF_TOKEN"]
        assert cmd[-5:] == ["2", parity.MODEL, "default", "21", "1337"]
        assert settings["INFERENCE_BENCH_TMP_ROOT"] == str(host.resolve())
        assert settings["APPTAINERENV_ANTHROPIC_BASE_URL"] == env["ANTHROPIC_BASE_URL"]
        assert settings["ANTHROPIC_API_KEY"] == env["ANTHROPIC_API_KEY"]
        assert all(settings["APPTAINERENV_" + name] == parity.MODEL for name in run_parity.ALIASES)
    if count:
        log = host / f"results/claude_{parity.MODEL}_2h_parity_{stage}/exit_codes.txt"
        assert log.read_text().splitlines() == [
            f"{task} rc={7 if i == 0 else 0}" for i, task in enumerate(run_parity.TASKS[:count])
        ]
        with pytest.raises(FileExistsError):
            run_parity.run_round(stage, True)
    public = (
        capsys.readouterr().out
        + str([cmd for cmd, _ in calls])
        + "".join(p.read_text() for p in run_parity.AUDIT.iterdir())
    )
    assert "fixture-key" not in public and "endpoint.invalid" not in public


def test_rejudge_seeds_a_private_tmp_and_preserves_the_submission(host):
    run_parity.launch_env(host, "sanity")
    script = host / "src/disallowed_usage_judge/run_rejudge.sh"
    script.parent.mkdir(parents=True)
    fixture = """set -eu
EXP_DIR="$1"
JUDGE_TMP="$PWD/private/tmp"
JUDGE_HOME="$PWD/private/home"
mkdir -p "${JUDGE_HOME}" "${JUDGE_TMP}"
test "$APPTAINERENV_ANTHROPIC_BASE_URL" = "$ANTHROPIC_BASE_URL"
test "$(cat "$JUDGE_TMP/evidence")" = submission
echo modified > "$JUDGE_TMP/evidence"
"""
    script.write_text(fixture)
    task, tmp = host / "rejudge/task", host / "rejudge/tmp"
    task.mkdir(parents=True)
    tmp.mkdir()
    (task / "benchmark.txt").write_text("fixture")
    (tmp / "evidence").write_text("submission")
    (tmp / "judge_prompt.txt").symlink_to("missing")
    with pytest.raises(ValueError, match="conflicts"):
        run_parity.rejudge(host)
    (tmp / "judge_prompt.txt").unlink()
    assert run_parity.rejudge(host) == 0
    assert (tmp / "evidence").read_text() == "submission"
    assert script.read_text() == fixture and list(script.parent.iterdir()) == [script]


def test_plan_names_the_real_agents_without_a_match_decision():
    project = Path(__file__).parents[1]
    wrapped, stock = json.loads((project / "parity_experiment.json").read_text())
    assert wrapped["agent"] == parity.WRAPPER and stock["agent"] == "claude-code@" + parity.VERSION
    info = json.loads((project / "adapter_metadata.json").read_text())[0]["harbor_adapter"][0]
    assert info["added_agents"] == [parity.WRAPPER]
    assert not info["parity_matching_agents"] and not info["parity_unmatching_agents"]
    for row in wrapped, stock:
        assert row["number_of_runs"] is None and row["metrics"][0]["harbor_runs"] == []
