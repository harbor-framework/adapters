from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest
from conftest import commit_all, write

from harness_bench import catalog
from harness_bench.adapter import (
    GenerationOptions,
    HarnessBenchAdapter,
    SelectionError,
)
from harness_bench.main import main
from harness_bench.overrides import EXCLUSIONS, OVERRIDES, Exclusion, TaskOverride
from harness_bench.storage import Dataset, DatasetError, file_checksums


def generate(checkout: Path, output: Path, **options) -> list[str]:
    return [
        path.name for path in HarnessBenchAdapter(output, checkout, **options).run()
    ]


def read_task(root: Path) -> dict:
    return tomllib.loads((root / "task.toml").read_text(encoding="utf-8"))


def test_generates_both_suites_with_distinct_ids(checkout: Path, tmp_path: Path):
    names = generate(checkout, tmp_path / "out")
    assert names == [
        "general-001-alpha",
        "general-002-hooked",
        "general-003-service",
        "multimodal-001-page",
    ]


def test_task_toml_isolates_agent_and_verifier(checkout: Path, tmp_path: Path):
    generate(checkout, tmp_path / "out")
    config = read_task(tmp_path / "out/general-001-alpha")
    assert config["task"]["name"] == "harness-bench/general-001-alpha"
    assert config["task"]["description"] == 'Synthetic "001-alpha"'
    assert config["agent"]["user"] == "node"
    assert config["agent"]["network_mode"] == "allowlist"
    assert config["verifier"]["environment_mode"] == "separate"
    assert config["verifier"]["environment"]["network_mode"] == "no-network"
    assert "healthcheck" not in config["environment"]
    assert config["metadata"]["semantic_judge"] == "deterministic-only"


def test_instruction_has_paths_and_change_contract(checkout: Path, tmp_path: Path):
    generate(checkout, tmp_path / "out")
    text = (tmp_path / "out/general-001-alpha/instruction.md").read_text("utf-8")
    assert text.startswith("Write answer.txt in /workspace.\n\n---\n")
    assert "- Create: `answer.txt`\n- Modify: none\n- Delete: none\n" in text
    assert text.endswith("temporary files in `/tmp`.\n")


@pytest.mark.parametrize(
    "name", ["general-001-alpha", "general-002-hooked", "general-003-service"]
)
def test_agent_visible_files_hold_no_hidden_material(
    checkout: Path, tmp_path: Path, name: str
):
    """Only the controller image, which the agent never enters, may differ."""
    generate(checkout, tmp_path / "out")
    root = tmp_path / "out" / name
    visible = [root / "instruction.md"] + [
        path
        for path in (root / "environment").rglob("*")
        if path.is_file()
        and "controller" not in path.relative_to(root / "environment").parts
    ]
    markers = ("HIDDEN_TEST_MARKER", "REFERENCE_ANSWER_MARKER", "PRIVATE_STATE_MARKER")
    for path in visible:
        text = path.read_text(encoding="utf-8")
        assert not any(marker in text for marker in markers), path


def test_hook_task_prepares_in_main_container(checkout: Path, tmp_path: Path):
    generate(checkout, tmp_path / "out")
    root = tmp_path / "out/general-002-hooked"
    config = read_task(root)
    assert "hb_control.py start" in config["environment"]["healthcheck"]["command"]
    assert not (root / "environment/docker-compose.yaml").exists()
    assert (root / "environment/control/seed/input.txt").is_file()
    # The seed is copied at startup, so the image layer must not hold it twice.
    assert not (root / "environment/workspace").exists()


def test_service_task_uses_a_separate_controller(checkout: Path, tmp_path: Path):
    generate(checkout, tmp_path / "out")
    root = tmp_path / "out/general-003-service"
    config = read_task(root)
    assert config["artifacts"][0]["service"] == "controller"
    assert config["verifier"]["collect"][0]["service"] == "controller"
    assert config["agent"]["allowed_hosts"][0] == "controller"
    control = json.loads(
        (root / "environment/controller/control/config.json").read_text("utf-8")
    )
    url = control["rendered_state"]["MOCK_SITE_BASE"]
    assert url.startswith("http://controller:8080/appointment/")
    assert url in (root / "instruction.md").read_text("utf-8")
    assert not (root / "environment/control").exists()


def test_offline_agent_still_reaches_the_task_service(checkout: Path, tmp_path: Path):
    options = GenerationOptions(agent_network="no-network")
    generate(checkout, tmp_path / "out", options=options)
    plain = read_task(tmp_path / "out/general-001-alpha")["agent"]
    assert plain["network_mode"] == "no-network"
    service = read_task(tmp_path / "out/general-003-service")["agent"]
    assert service["network_mode"] == "allowlist"
    assert service["allowed_hosts"] == ["controller"]


def test_reference_excludes_trusted_evidence(checkout: Path, tmp_path: Path):
    reference = checkout / "tasks/001-alpha/tests/reference"
    write(reference / ".hb_gold20_execution.json", "{}")
    write(reference / "setup_reference.py", "def apply_reference(*_): ...\n")
    commit = commit_all(checkout)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(catalog, "UPSTREAM_COMMIT", commit)
        generate(checkout, tmp_path / "out", task_ids=["001-alpha"])
    solution = tmp_path / "out/general-001-alpha/solution"
    assert (solution / "setup_reference.py").is_file()
    assert [p.name for p in (solution / "reference").iterdir()] == ["answer.txt"]


def test_judge_is_opt_in_and_scoped_to_judge_tasks(checkout: Path, tmp_path: Path):
    options = GenerationOptions(
        judge_model="judge", judge_base_url="https://judge.example.invalid/v1"
    )
    generate(checkout, tmp_path / "out", options=options)
    judged = read_task(tmp_path / "out/general-001-alpha")["verifier"]
    assert judged["environment"]["allowed_hosts"] == ["judge.example.invalid"]
    assert (
        judged["env"]["HARNESSBENCH_JUDGE_API_KEY"] == "${HARNESSBENCH_JUDGE_API_KEY}"
    )
    other = read_task(tmp_path / "out/general-002-hooked")["verifier"]
    assert other["environment"]["network_mode"] == "no-network"
    assert "env" not in other


@pytest.mark.parametrize(
    "values",
    [
        {"judge_model": "judge"},
        {"judge_base_url": "https://judge.example.invalid"},
        {"judge_model": "judge", "judge_base_url": "ftp://judge.example.invalid"},
        {"judge_model": "judge", "judge_base_url": "https://user:key@judge.invalid"},
        {"agent_network": "open"},
    ],
)
def test_rejects_incomplete_options(values: dict):
    with pytest.raises(ValueError):
        GenerationOptions(**values)


def test_selection(checkout: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    out = tmp_path / "out"
    assert generate(checkout, out / "a", limit=1) == ["general-001-alpha"]
    assert generate(checkout, out / "b", suite="multimodal") == ["multimodal-001-page"]
    ids = ["multimodal-001-page", "001-alpha", "general-001-alpha"]
    assert generate(checkout, out / "c", task_ids=ids) == [
        "multimodal-001-page",
        "general-001-alpha",
    ]
    with pytest.raises(SelectionError, match="unknown task IDs: missing"):
        generate(checkout, out / "d", task_ids=["missing"])
    with pytest.raises(SelectionError):
        generate(checkout, out / "e", limit=0)
    monkeypatch.setitem(EXCLUSIONS, "001-alpha", Exclusion("test", "a stated reason"))
    assert "general-001-alpha" not in generate(checkout, out / "f")
    with pytest.raises(SelectionError, match="a stated reason"):
        generate(checkout, out / "g", task_ids=["001-alpha"])
    assert "general-001-alpha" in generate(checkout, out / "h", include_excluded=True)


def test_repeated_run_is_a_no_op_and_output_is_reproducible(
    checkout: Path, tmp_path: Path
):
    generate(checkout, tmp_path / "a")
    before = file_checksums(tmp_path / "a")
    assert generate(checkout, tmp_path / "a") == []
    generate(checkout, tmp_path / "b")
    assert file_checksums(tmp_path / "a") == before == file_checksums(tmp_path / "b")


def test_manifest_uses_relative_paths_and_checksums(checkout: Path, tmp_path: Path):
    generate(checkout, tmp_path / "out")
    text = (tmp_path / "out/manifest.json").read_text("utf-8")
    assert str(tmp_path) not in text
    manifest = json.loads(text)
    assert manifest["identity"]["source_commit"] == catalog.UPSTREAM_COMMIT
    record = manifest["tasks"]["general-001-alpha"]
    assert record["source_task_id"] == "001-alpha"
    assert record["files"] == file_checksums(tmp_path / "out/general-001-alpha")


def test_failed_overwrite_keeps_the_old_task(
    checkout: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    out = tmp_path / "out"
    generate(checkout, out)
    before = file_checksums(out)

    def fail(self, task, output):
        write(output / "partial.txt", "partial")
        raise OSError("disk full")

    monkeypatch.setattr(HarnessBenchAdapter, "build_task", fail)
    with pytest.raises(OSError, match="disk full"):
        generate(checkout, out, overwrite=True)
    assert file_checksums(out) == before


def test_interrupted_run_resumes(
    checkout: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    out = tmp_path / "out"
    original = HarnessBenchAdapter.build_task

    def interrupt(self, task, output):
        original(self, task, output)
        if task.task_id == "002-hooked":
            raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(HarnessBenchAdapter, "build_task", interrupt)
        with pytest.raises(KeyboardInterrupt):
            generate(checkout, out)
    assert not (out / "general-002-hooked").exists()
    assert generate(checkout, out) == [
        "general-002-hooked",
        "general-003-service",
        "multimodal-001-page",
    ]
    generate(checkout, tmp_path / "clean")
    assert file_checksums(out) == file_checksums(tmp_path / "clean")


def test_a_second_writer_is_refused(checkout: Path, tmp_path: Path):
    """Two writers would delete each other's staging files and keep the rest."""
    out = tmp_path / "out"
    generate(checkout, out)
    before = file_checksums(out)
    with Dataset(out, {}).locked():
        with pytest.raises(DatasetError, match="another process is writing"):
            generate(checkout, out, overwrite=True)
        assert file_checksums(out) == before
    assert generate(checkout, out, overwrite=True)
    assert file_checksums(out) == before


def test_interrupted_option_change_never_mixes_tasks(
    checkout: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A resumed run must not keep tasks that have the old options."""
    out, options = tmp_path / "out", GenerationOptions(agent_network="no-network")
    generate(checkout, out)
    original = HarnessBenchAdapter.build_task

    def interrupt(self, task, output):
        if task.task_id == "002-hooked":
            raise KeyboardInterrupt
        original(self, task, output)

    with monkeypatch.context() as patch:
        patch.setattr(HarnessBenchAdapter, "build_task", interrupt)
        with pytest.raises(KeyboardInterrupt):
            generate(checkout, out, options=options, overwrite=True)
    assert generate(checkout, out, options=options) == [
        "general-002-hooked",
        "general-003-service",
        "multimodal-001-page",
    ]
    generate(checkout, tmp_path / "clean", options=options)
    assert file_checksums(out) == file_checksums(tmp_path / "clean")


def test_interrupted_swap_restores_the_backup(checkout: Path, tmp_path: Path):
    out = tmp_path / "out"
    generate(checkout, out)
    before = file_checksums(out)
    task = out / "general-001-alpha"
    task.rename(out / ".harness-bench-backup-0123--general-001-alpha")
    write(out / ".harness-bench-new-0123--general-001-alpha/partial.txt", "partial")
    assert generate(checkout, out) == []
    assert file_checksums(out) == before


def test_rejects_mixed_subsets_and_foreign_directories(checkout: Path, tmp_path: Path):
    out = tmp_path / "out"
    generate(checkout, out, suite="general")
    for overwrite in (False, True):
        with pytest.raises(DatasetError, match="outside this selection"):
            generate(checkout, out, suite="multimodal", overwrite=overwrite)
    write(tmp_path / "foreign/notes/file.txt", "keep me")
    with pytest.raises(DatasetError, match="without a manifest"):
        generate(checkout, tmp_path / "foreign")
    assert (tmp_path / "foreign/notes/file.txt").read_text() == "keep me"


def test_local_edits_and_option_changes_need_overwrite(checkout: Path, tmp_path: Path):
    out = tmp_path / "out"
    generate(checkout, out)
    write(out / "general-001-alpha/instruction.md", "edited")
    with pytest.raises(DatasetError, match="differs from the manifest"):
        generate(checkout, out)
    public = GenerationOptions(agent_network="public")
    with pytest.raises(DatasetError, match="other options"):
        generate(checkout, out, options=public)
    assert len(generate(checkout, out, options=public, overwrite=True)) == 4
    config = read_task(out / "general-001-alpha")
    assert config["agent"]["network_mode"] == "public"


def test_refuses_an_unpinned_or_modified_checkout(checkout: Path, tmp_path: Path):
    write(checkout / "tasks/001-alpha/instruction.md", "changed\n")
    with pytest.raises(catalog.CatalogError, match="local changes"):
        generate(checkout, tmp_path / "out")
    commit_all(checkout)
    with pytest.raises(catalog.CatalogError, match="expected Harness-Bench"):
        generate(checkout, tmp_path / "out")
    assert generate(checkout, tmp_path / "out", allow_unpinned=True)


def test_every_exclusion_states_its_kind_and_reason():
    for exclusion in EXCLUSIONS.values():
        assert exclusion.kind in {"nested-docker", "license-review"}
        assert len(exclusion.reason) > 40


def test_attribution_reaches_the_task(
    checkout: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    credit = 'Adapted from "Example", CC BY 4.0.'
    monkeypatch.setitem(OVERRIDES, "001-alpha", TaskOverride(attribution=credit))
    generate(checkout, tmp_path / "out")
    for name, expected in {"001-alpha": credit, "002-hooked": None}.items():
        metadata = read_task(tmp_path / f"out/general-{name}")["metadata"]
        assert metadata.get("attribution") == expected


def test_command_line(checkout: Path, tmp_path: Path, capsys: pytest.CaptureFixture):
    base = ["--source-dir", str(checkout), "--output-dir", str(tmp_path / "out")]
    assert main([*base, "--limit", "1"]) == 0
    assert (tmp_path / "out/general-001-alpha/task.toml").is_file()
    assert main([*base, "--task-ids", "unknown"]) == 2
    assert main(["--list-excluded"]) == 0
    assert "267-eldercare-research-evidence-report" in capsys.readouterr().out


def test_pre_cleanup_dataset_requires_regeneration(checkout: Path, tmp_path: Path):
    out = tmp_path / "old"
    generate(checkout, out)
    manifest = out / "manifest.json"
    data = json.loads(manifest.read_text())
    data["identity"].pop("capture_sha256", None)
    manifest.write_text(json.dumps(data))
    with pytest.raises(DatasetError, match="overwrite"):
        generate(checkout, out)
    assert len(generate(checkout, out, overwrite=True)) == 4
