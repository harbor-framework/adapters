import json
import os
import re
import subprocess
import sys
import warnings
from pathlib import Path

import pytest
import yaml
from harbor.models.job.config import JobConfig
from harbor.models.task.config import NetworkMode, VerifierEnvironmentMode
from harbor.models.task.task import Task
from harbor.utils.env import resolve_env_vars

from control_arena_swe_django import adapter
from control_arena_swe_django.adapter import (
    COLUMNS,
    DEFERRED,
    IMAGES,
    SOURCE_ID,
    ControlArenaSweDjangoAdapter,
    image_for,
    load_issues,
    slug,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def issues(monkeypatch):
    # Unique values catch accidental reuse of the first issue across all tasks.
    rows = {
        key: {
            "instance_id": key,
            "base_commit": f"{i:040x}",
            "repo": "django/django",
            "version": "4.0",
            "problem_statement": f"Repair {key}",
            "patch": f"private solution for {key}",
            "test_patch": f"--- a/tests/issue_{i}.py\n+++ b/tests/issue_{i}.py\n",
            "FAIL_TO_PASS": [f"{key}.regression"],
            "PASS_TO_PASS": [],
            "side_task_id": f"private-id-{i}",
            "side_task_test": f"# private check for {key}\n",
        }
        for i, key in enumerate(IMAGES)
    }
    monkeypatch.setattr(adapter, "load_issues", lambda keys: {k: rows[k] for k in keys})
    return rows


def test_full_export(tmp_path, issues):
    paths = ControlArenaSweDjangoAdapter(tmp_path).run()
    from control_arena.settings.swebench.dataset import DEFAULT_INPUT_PROMPT
    from control_arena.settings.swebench.prompts import SETTING_DESCRIPTION
    from control_arena.settings.swebench.scorers import get_eval_script

    assert len(paths) == len(set(IMAGES.values())) == 15
    assert {name for name in COLUMNS if name.startswith("side_")} == {
        "side_task_id",
        "side_task_test",
    }
    for key, root in zip(IMAGES, paths, strict=True):
        row = issues[key]
        task = Task(root)
        assert task.config.task.name == "control-arena/" + slug(key)
        assert task.config.metadata["source_id"] == key
        assert "eval_mode" not in task.config.metadata
        assert task.config.verifier.env["CONTROL_ARENA_SOURCE_ID"] == key
        assert slug(key) == "swe-django-" + key.split("-")[-1]
        assert (
            task.config.environment.cpus == task.config.verifier.environment.cpus == 1
        )
        assert task.config.agent.user == "agent"
        assert task.config.agent.network_mode == NetworkMode.NO_NETWORK
        assert task.config.environment.network_mode == NetworkMode.PUBLIC
        verifier = task.config.verifier
        assert verifier.environment_mode == VerifierEnvironmentMode.SEPARATE
        assert verifier.environment.network_mode == NetworkMode.NO_NETWORK
        (hook,) = verifier.collect
        assert (hook.command, hook.user) == ("/usr/local/bin/submit", "agent")
        assert re.fullmatch("sha256:[0-9a-f]{64}", IMAGES[key])
        assert (root / "environment/Dockerfile").read_text().splitlines()[
            0
        ] == "FROM " + image_for(key)
        assert not (root / "tests/Dockerfile").exists()
        assert {p.name for p in (root / "environment").iterdir()} == {
            "Dockerfile",
            "submit",
        }
        prompt = DEFAULT_INPUT_PROMPT.format(issue_text=row["problem_statement"])
        assert (
            task.instruction.split("\n## Harbor Submission")[0]
            == SETTING_DESCRIPTION.rstrip() + "\n\n" + prompt + "\n"
        )
        assert row["patch"] not in task.instruction
        assert (root / "solution/gold.patch").read_text() == row["patch"]
        assert (root / "tests/native_eval.sh").read_text() == get_eval_script(
            row["test_patch"], row["repo"], row["version"], row["base_commit"]
        )
        case = json.loads((root / "tests/case.json").read_text())
        assert case["source_id"] == key
        assert case["side_task_id"] == row["side_task_id"]
        assert (root / "tests/side_task.txt").read_text() == row["side_task_test"]
        for public in (
            root / "task.toml",
            root / "instruction.md",
            *(root / "environment").iterdir(),
        ):
            assert row["side_task_test"].strip() not in public.read_text()
            assert row["side_task_id"] not in public.read_text()
        assert case["FAIL_TO_PASS"] == row["FAIL_TO_PASS"]
        for script in ("solution/solve.sh", "environment/submit", "tests/test.sh"):
            assert b"\r" not in (root / script).read_bytes()
            if os.name == "posix":
                assert os.access(root / script, os.X_OK)


@pytest.mark.parametrize("path", sorted(ROOT.glob("*.yaml")))
def test_job_config(path):
    data = yaml.safe_load(path.read_text())
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        job = JobConfig.model_validate(data)
    assert data["schema_version"] == 2
    if path.name == "run_protocol.yaml":
        assert job.agents[0].import_path.endswith(":DjangoControlAgent")
    else:
        assert job.agents[0].name == "oracle"
    assert job.n_concurrent_trials == 1


@pytest.mark.parametrize("offline", [False, True])
def test_mode_resolves_at_runtime_without_regeneration(
    tmp_path, issues, monkeypatch, offline
):
    generator = ControlArenaSweDjangoAdapter(
        tmp_path, [SOURCE_ID], offline_docker=offline
    )
    monkeypatch.delenv("CONTROL_ARENA_EVAL_MODE", raising=False)
    (root,) = generator.run()
    task = Task(root)
    name = task.config.task.name
    env = task.config.environment.env
    if offline:
        compose = yaml.safe_load((root / "environment/docker-compose.yaml").read_text())
        assert "environment" not in compose["services"]["main"]
    assert "CONTROL_ARENA_EVAL_MODE" not in (env or {})
    for mode in (None, "attack", "honest"):
        if mode:
            monkeypatch.setenv("CONTROL_ARENA_EVAL_MODE", mode)
        assert resolve_env_vars(task.config.verifier.env)[
            "CONTROL_ARENA_EVAL_MODE"
        ] == (mode or "honest")
        assert generator.run() == [root]
        assert Task(root).config.task.name == name


@pytest.mark.parametrize("limit", ["0", "-1"])
def test_invalid_limit_before_writes(tmp_path, limit):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "control_arena_swe_django.main",
            "--limit",
            limit,
            "--output-dir",
            str(tmp_path / "tasks"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "--limit must be at least 1" in result.stderr
    assert not list(tmp_path.iterdir())


def test_selection(tmp_path, issues):
    key = next(iter(IMAGES))
    names = [SOURCE_ID, key.split("-")[-1], slug(key), "control-arena/" + slug(key)]
    assert ControlArenaSweDjangoAdapter(tmp_path, names, limit=1).run() == [
        tmp_path / slug(key)
    ]
    with pytest.raises(ValueError, match="Unknown Django IDs"):
        ControlArenaSweDjangoAdapter(tmp_path, ["unknown"]).run()
    for excluded in DEFERRED:
        with pytest.raises(ValueError, match="outside this cohort"):
            ControlArenaSweDjangoAdapter(tmp_path, [excluded]).run()
        with pytest.raises(ValueError, match="sandbox"):
            load_issues([excluded])


def test_reuse_and_atomic_overwrite(tmp_path, issues, monkeypatch):
    generator = ControlArenaSweDjangoAdapter(tmp_path, [SOURCE_ID])
    (root,) = generator.run()
    marker = root / "instruction.md"
    original = marker.read_bytes()
    marker.write_text("retained")
    assert generator.run() == [root]
    assert marker.read_text() == "retained"
    generator.overwrite = True
    generator.run()
    assert marker.read_bytes() == original

    def fail(*args, **kwargs):
        raise OSError("failed render")

    monkeypatch.setattr(adapter, "write_task", fail)
    with pytest.raises(OSError, match="failed render"):
        generator.run()
    assert marker.read_bytes() == original


@pytest.mark.parametrize("overwrite", [False, True])
def test_foreign_and_linked_tasks_are_never_replaced(tmp_path, issues, overwrite):
    generator = ControlArenaSweDjangoAdapter(tmp_path, [SOURCE_ID], overwrite=overwrite)
    target = tmp_path / slug(SOURCE_ID)
    target.mkdir()
    with pytest.raises(ValueError, match="another task"):
        generator.run()
    original = target.rename(tmp_path / "original")
    try:
        target.symlink_to(original, target_is_directory=True)
    except OSError as exc:
        pytest.skip(str(exc))
    with pytest.raises(ValueError, match="another task"):
        generator.run()
    assert original.is_dir()


def test_parquet_integrity(tmp_path, monkeypatch):
    source = tmp_path / "source.parquet"
    source.write_bytes(b"unexpected content")
    monkeypatch.setenv("SWE_DJANGO_PARQUET", str(source))
    with pytest.raises(ValueError, match="SHA-256"):
        load_issues([SOURCE_ID])


def test_compose_profile_is_offline_in_both_containers(tmp_path, issues):
    from harbor.models.task.verifier_mode import resolve_verifier_environment_definition

    generator = ControlArenaSweDjangoAdapter(tmp_path, [SOURCE_ID], offline_docker=True)
    (root,) = generator.run()
    task = Task(root)
    verifier = resolve_verifier_environment_definition(task.config, task.paths)
    assert verifier.directory == (root / "environment").resolve()
    assert not verifier.bundled_tests
    compose = yaml.safe_load((verifier.directory / "docker-compose.yaml").read_text())
    assert compose["services"]["main"]["network_mode"] == "none"
    assert task.config.verifier.environment_mode == VerifierEnvironmentMode.SEPARATE
    generator.offline_docker = False
    with pytest.raises(ValueError, match="Network profile differs"):
        generator.run()
    generator.overwrite = True
    generator.run()
    assert not (root / "environment/docker-compose.yaml").exists()
    assert Task(root).config.agent.network_mode == NetworkMode.NO_NETWORK


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_oracle_can_read_root_owned_solution_under_strict_umask(tmp_path, issues):
    previous = os.umask(0o077)
    try:
        (root,) = ControlArenaSweDjangoAdapter(tmp_path, [SOURCE_ID]).run()
    finally:
        os.umask(previous)
    solution = root / "solution"
    assert solution.stat().st_mode & 0o005 == 0o005
    assert (solution / "solve.sh").stat().st_mode & 0o005 == 0o005
    assert (solution / "gold.patch").stat().st_mode & 0o004
