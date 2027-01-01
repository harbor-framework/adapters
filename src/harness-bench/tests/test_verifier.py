"""Verifier plumbing with stubbed upstream modules; see test_upstream.py too."""

from __future__ import annotations

import importlib.util
import io
import json
import tarfile
from pathlib import Path
from types import ModuleType

import pytest

VERIFIER = (
    Path(__file__).parents[1] / "src/harness_bench/task-template/tests/hb_verify.py"
)


@pytest.fixture
def verifier(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    names = {
        "harnessbench": (),
        "harnessbench.grading": (),
        "harnessbench.grading.oracle_contract": (
            "manifest_sha256",
            "workspace_manifest",
        ),
        "harnessbench_runner": (
            "aggregate_workspace_mutations",
            "grader_contract_error",
            "make_readable",
            "measure_agent_workspace_mutation",
        ),
    }
    for name, functions in names.items():
        module = ModuleType(name)
        for function in functions:
            setattr(module, function, lambda *_, **__: None)
        monkeypatch.setitem(__import__("sys").modules, name, module)
    spec = importlib.util.spec_from_file_location("hb_verify", VERIFIER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("LOGS", "STAGING", "SUBMISSION", "TESTS"):
        monkeypatch.setattr(module, name, tmp_path / name.lower())
    return module


@pytest.mark.parametrize(
    ("score", "success", "expected"),
    [
        (1.0, True, (1.0, 1.0, 1.0)),
        (0.8, True, (0.8, 1.0, 0.0)),
        (0.9, False, (0.9, 0.0, 0.0)),
        (1.0, False, (1.0, 0.0, 0.0)),
        (0, False, (0.0, 0.0, 0.0)),
    ],
)
def test_score_pass_and_full_score_are_separate(verifier, score, success, expected):
    result = {"outcome_score": score, "task_success": success}
    values = verifier.rewards(result, False)
    names = ("reward", "task_success", "full_score")
    assert tuple(values[name] for name in names) == expected
    assert values["semantic_judge_unresolved"] == 0.0


@pytest.mark.parametrize(
    "result",
    [
        {},
        {"outcome_score": True, "task_success": True},
        {"outcome_score": "1", "task_success": True},
        {"outcome_score": 1.01, "task_success": True},
        {"outcome_score": -0.1, "task_success": False},
        {"outcome_score": float("nan"), "task_success": False},
        {"outcome_score": 1.0},
    ],
)
def test_malformed_grader_result_is_not_a_score(verifier, result):
    with pytest.raises(verifier.InfrastructureError):
        verifier.rewards(result, False)


def test_missing_submission_is_an_infrastructure_error(verifier, tmp_path: Path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/config.json").write_text('{"task_id": "x"}')
    logs = tmp_path / "logs"
    logs.mkdir()
    for name in ("reward.json", "reward.txt"):  # stale or planted
        (logs / name).write_text("1")
    assert verifier.main() == 1
    assert [path.name for path in logs.iterdir()] == ["infrastructure_error.json"]
    error = json.loads((logs / "infrastructure_error.json").read_text("utf-8"))
    assert error["type"] == "InfrastructureError"


@pytest.mark.parametrize("name", ["/etc/x", "../x", "workspace/../../x"])
def test_unsafe_archive_members_are_rejected(verifier, tmp_path: Path, name: str):
    path = tmp_path / "bad.tar"
    with tarfile.open(path, "w") as archive:
        archive.addfile(tarfile.TarInfo(name), io.BytesIO())
    with pytest.raises(verifier.InfrastructureError, match="unsafe archive member"):
        verifier.extract(path, tmp_path / "out")


def test_grader_environment_carries_no_secret(verifier, monkeypatch):
    monkeypatch.setenv("HARNESSBENCH_JUDGE_API_KEY", "synthetic-secret")
    environment = verifier.grader_environment(
        {
            "task_id": "x",
            "required_artifacts": ["a"],
            "outcome_test": "tests/test_outcome.py",
            "cases_manifest": {},
            "semantic_judge": None,
        }
    )
    assert "synthetic-secret" not in json.dumps(environment)
    assert environment["HARNESSBENCH_SEMANTIC_JUDGE_JSON"] == ""


@pytest.mark.parametrize("link", ["web", "node_modules", "bin"])
def test_pack_removes_only_offline_dependencies(tmp_path: Path, link: str):
    path = VERIFIER.parents[1] / "environment/control/hb_control.py"
    spec = importlib.util.spec_from_file_location("hb_control", path)
    assert spec and spec.loader
    control = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(control)
    work = tmp_path / "workspace"
    work.mkdir()
    control.__dict__.update(
        STATE=tmp_path, WORKSPACE=work, SUBMISSION=tmp_path / "submission.tar.gz"
    )
    outside = tmp_path / "outside"
    (outside / "node_modules").mkdir(parents=True)
    (work / "other").symlink_to(outside)
    web = work / "web"
    if link == "web":
        web.symlink_to(outside)
    else:
        web.mkdir()
        (web / "index.html").write_text("ok")
        modules = web / "node_modules"
        if link == "node_modules":
            modules.symlink_to(outside)
        else:
            modules.mkdir()
            (modules / ".bin").symlink_to(outside)
            (modules / "file").touch()
    control.pack_submission({"task_id": "001", "preserve_file_identity": True})
    assert (outside / "node_modules").is_dir()
    with tarfile.open(control.SUBMISSION) as archive:
        assert archive.getmember("workspace/other").issym()
        if link == "web":
            assert archive.getmember("workspace/web").issym()
        else:
            assert archive.getmember("workspace/web/index.html").isfile()
        assert not any("node_modules" in n for n in archive.getnames())
    assert "node_modules" not in (tmp_path / "capture.json").read_text()
