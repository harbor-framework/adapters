"""A small synthetic Harness-Bench checkout. No upstream content is copied."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from harness_bench import catalog

RUNNER = """
from __future__ import annotations


def safe_chmod(path, mode):
    path.chmod(mode)


def make_readable(path):
    safe_chmod(path, 0o755)


def aggregate_workspace_mutations(reports, *, contract):
    return {"reports": reports, "contract": contract}


def measure_agent_workspace_mutation(before, after, *, contract):
    return {}


def grader_contract_error(result):
    return ""


def attach_semantic_judge(*, task, oracle_result):
    return None


def not_copied():
    raise AssertionError
"""

CONTROLLER_HOOKS = """
def prepare_runtime(context):
    return {"MOCK_SITE_BASE": "pinned"}


def quiesce_environment(context, state, round_index):
    return None
"""


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_task(tasks: Path, task_id: str, **extra: Any) -> Path:
    root = tasks / task_id
    metadata = {
        "schema_version": 2,
        "task_id": task_id,
        "title": f'Synthetic "{task_id}"',
        "prompt_file": "instruction.md",
        "workspace_dir": "workspace",
        "timeout_sec": 600,
        "difficulty": "easy",
        "domain": "Testing",
        "task_category": "Synthetic",
        "task_subcategory": "Fixture",
        "required_artifacts": ["answer.txt"],
        "mutation_contract": {
            "allowed_created": ["answer.txt"],
            "allowed_modified": [],
            "allowed_deleted": [],
        },
        "outcome_test": "tests/test_outcome.py",
        "cases_file": "tests/cases.yaml",
        **extra,
    }
    write(root / "task.yaml", yaml.safe_dump(metadata))
    write(root / "instruction.md", "Write answer.txt in $WORKSPACE.\n")
    write(root / "workspace/input.txt", "input\n")
    write(root / "workspace/__pycache__/junk.pyc", "junk")
    write(root / "tests/test_outcome.py", "HIDDEN_TEST_MARKER = 1\n")
    write(root / "tests/cases.yaml", "cases: []\n")
    write(root / "tests/reference/answer.txt", "REFERENCE_ANSWER_MARKER\n")
    return root


def commit_all(root: Path) -> str:
    def git(*arguments: str) -> str:
        environment = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
        }
        return subprocess.run(
            ["git", "-C", str(root), *arguments],
            check=True,
            capture_output=True,
            text=True,
            env=environment,
        ).stdout.strip()

    if not (root / ".git").exists():
        git("init", "--quiet")
    git("add", "--all", "--force")
    identity = ("-c", "user.name=test", "-c", "user.email=test@example.invalid")
    git(*identity, "commit", "--quiet", "--message", "synthetic")
    return git("rev-parse", "HEAD")


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "upstream"
    ids = {
        "general": ["001-alpha", "002-hooked", "003-service"],
        "multimodal": ["001-page"],
    }
    for suite, (relative, _count) in catalog.SUITES.items():
        base = root / relative
        write(base / "catalog/release.yaml", "active_manifest: active\n")
        write(base / "catalog/active.yaml", yaml.safe_dump({"task_ids": ids[suite]}))
    write_task(root / "tasks", "001-alpha", semantic_judge={"score_role": "synthetic"})
    hooked = write_task(
        root / "tasks", "002-hooked", hooks_module="environment/hooks.py"
    )
    write(
        hooked / "environment/hooks.py",
        "def prepare_runtime(context):\n    return {}\n",
    )
    service = write_task(
        root / "tasks", "003-service", hooks_module="environment/hooks.py"
    )
    write(service / "environment/hooks.py", CONTROLLER_HOOKS)
    write(service / "environment/service.py", "PRIVATE_STATE_MARKER = 1\n")
    write(service / "instruction.md", "Use $MOCK_SITE_BASE.\n")
    write_task(root / "suites/multimodal26/tasks", "001-page")
    write(root / "tools/run_benchmark.py", RUNNER)
    write(root / "LICENSE", "license\n")
    write(root / "src/harnessbench/__init__.py", "")
    write(root / "src/harnessbench/grading/__init__.py", "")
    for name in (
        "openclaw/requirements.lock",
        "openclaw/verify_toolchain.py",
        "harnesses/multimodal-npm",
        "grader/requirements.lock",
        "grader/grade_entrypoint.py",
    ):
        write(root / "docker" / name, "synthetic\n")
    commit = commit_all(root)
    monkeypatch.setattr(catalog, "UPSTREAM_COMMIT", commit)
    monkeypatch.setattr(
        catalog,
        "SUITES",
        {"general": ("", 3), "multimodal": ("suites/multimodal26", 1)},
    )
    return root
