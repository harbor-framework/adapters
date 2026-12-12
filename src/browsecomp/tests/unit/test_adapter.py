"""Offline scaffold and private-staging checks using invented records only."""

import ast
import base64
import builtins
import json
import socket
import subprocess
import tomllib
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
import requests

import browsecomp.main as cli
from browsecomp import official
from browsecomp.adapter import (
    SCAFFOLD_NOTICE,
    TEMPLATE_DIR,
    BrowseCompAdapter,
    read_scaffold_index,
    task_directory_name,
)
from browsecomp.official import OfficialRow


@pytest.fixture(autouse=True)
def forbid_external_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Scaffold tests must not access a network, model, or subprocess")

    monkeypatch.setattr(urllib.request, "urlretrieve", forbidden)
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    monkeypatch.setattr(official, "urlopen", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(requests, "post", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)


@pytest.fixture
def invented_record() -> OfficialRow:
    return OfficialRow(
        index=0,
        question=(
            'Invented question: "quotes", backslash \\, newline\nnext line; '
            'tab\tand Unicode 中文 🧪; {braces}; """; "); raise RuntimeError("x")'
        ),
        answer='Invented exact answer: "雪" \\ $HOME `command`\nsecond line',
    )


def _export(
    output: Path,
    *,
    task_ids: set[int] | None = None,
    limit: int | None = None,
    overwrite: bool = False,
) -> Path:
    BrowseCompAdapter(output, task_ids=task_ids, limit=limit, overwrite=overwrite).run()
    return output / "browsecomp_001"


def _snapshot(directory: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(directory)): path.read_bytes()
        for path in directory.rglob("*")
        if path.is_file()
    }


def test_default_export_is_offline_and_covers_all_stable_ids(tmp_path: Path) -> None:
    output = tmp_path / "public"
    _export(output)
    names = {path.name for path in output.iterdir()}
    assert names == {f"browsecomp_{index:03d}" for index in range(1, 1267)}
    for index in (1, 30, 1266):
        task = output / task_directory_name(index)
        assert read_scaffold_index(task) == index
        manifest = json.loads((task / "scaffold.json").read_text())
        assert manifest["row"] == index
        assert manifest["task_name"] == f"browsecomp/browsecomp_{index:03d}"
        assert manifest["dataset_sha256"] == official.OFFICIAL_DATASET_SHA256
    assert not list(output.rglob("*.csv"))


def test_export_contains_no_resolved_question_answer_or_canary(
    tmp_path: Path, invented_record: OfficialRow
) -> None:
    task = _export(tmp_path / "public", limit=1)
    files = _snapshot(task)
    exported = b"\n".join(files.values())
    assert invented_record.question.encode() not in exported
    assert invented_record.answer.encode() not in exported
    assert base64.b64encode(invented_record.answer.encode()) not in exported
    assert b"synthetic-private-canary" not in exported
    assert (task / "instruction.md").read_text() == SCAFFOLD_NOTICE
    assert not (task / "solution/reference_answer.txt").exists()
    assert not (task / "environment/tests").exists()
    assert b"__QUESTION_LITERAL__" in files["tests/test_outputs.py"]
    assert b"__ANSWER_B64__" in files["tests/test_outputs.py"]


def test_export_does_not_accept_a_csv_input(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="offline"):
        BrowseCompAdapter(tmp_path / "public", csv_path=tmp_path / "missing.csv")
    assert not (tmp_path / "public").exists()


def test_subset_and_limit_preserve_one_based_source_identity(tmp_path: Path) -> None:
    output = tmp_path / "subset"
    _export(output, task_ids={1, 3, 1266}, limit=2)
    assert sorted(path.name for path in output.iterdir()) == [
        "browsecomp_001",
        "browsecomp_003",
    ]
    for index in (1, 3):
        task = output / task_directory_name(index)
        assert read_scaffold_index(task) == index
        config = tomllib.loads((task / "task.toml").read_text())
        assert config["task"]["name"] == f"browsecomp/browsecomp_{index:03d}"
        assert config["metadata"]["browsecomp_row"] == index


def test_public_config_uses_separate_verifier_and_answer_artifact(
    tmp_path: Path,
) -> None:
    task = _export(tmp_path / "public", limit=1)
    config = tomllib.loads((task / "task.toml").read_text())
    assert config.get("schema_version", config.get("version")) == "1.0"
    assert config["verifier"]["environment_mode"] == "separate"
    assert config["artifacts"] == ["/app/answer.txt"]
    assert config["verifier"]["environment"]["memory_mb"] > 0
    assert config["environment"]["env"] == {
        "BROWSECOMP_RUNTIME": "${BROWSECOMP_USE_LAUNCHER}"
    }
    assert all(author["name"] for author in config["task"]["authors"])
    assert (
        "COPY test.sh test_outputs.py /tests/"
        in (task / "tests/Dockerfile").read_text()
    )
    assert "COPY" not in (task / "environment/Dockerfile").read_text()
    assert not (task / "environment/tests").exists()
    for name in (
        "task.toml",
        "instruction.md",
        "environment/Dockerfile",
        "solution/solve.sh",
        "tests/test.sh",
        "tests/Dockerfile",
    ):
        assert (TEMPLATE_DIR / name).is_file()
        assert (task / name).is_file()


def test_overwrite_is_explicit_and_removes_stale_public_files(tmp_path: Path) -> None:
    output = tmp_path / "public"
    task = _export(output, limit=1)
    stale = task / "stale-public-note.txt"
    stale.write_text("old note")
    _export(output, limit=1)
    assert stale.exists()
    _export(output, limit=1, overwrite=True)
    assert not stale.exists()
    assert read_scaffold_index(task) == 1


@pytest.mark.parametrize("overwrite", [False, True])
def test_export_refuses_legacy_plaintext_even_with_overwrite(
    tmp_path: Path, overwrite: bool
) -> None:
    output = tmp_path / "legacy"
    task = output / "browsecomp_001"
    task.mkdir(parents=True)
    (task / "instruction.md").write_text("Invented old private question")
    (task / "reference.txt").write_text("Invented old private answer")
    before = _snapshot(output)
    with pytest.raises((OSError, ValueError, KeyError)):
        _export(output, limit=1, overwrite=overwrite)
    assert _snapshot(output) == before


def test_subset_export_rejects_unselected_legacy_before_any_write(
    tmp_path: Path,
) -> None:
    output = tmp_path / "public"
    _export(output, task_ids={2})
    legacy = output / "browsecomp_999"
    legacy.mkdir()
    (legacy / "instruction.md").write_text("Invented private question")
    (legacy / "gold.txt").write_text("Invented private answer")
    before = _snapshot(output)
    with pytest.raises((OSError, ValueError, KeyError)):
        _export(output, task_ids={1}, overwrite=True)
    assert _snapshot(output) == before
    assert not (output / "browsecomp_001").exists()


def test_export_rejects_root_files_before_any_write(tmp_path: Path) -> None:
    output = tmp_path / "public"
    _export(output, task_ids={2})
    (output / "old-private.csv").write_text("Invented cached private material")
    before = _snapshot(output)
    with pytest.raises(ValueError, match="fresh output directory"):
        _export(output, task_ids={1})
    assert _snapshot(output) == before
    assert not (output / "browsecomp_001").exists()


def test_export_rejects_symlink_output_root(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    _export(outside, task_ids={2})
    output = tmp_path / "public-link"
    output.symlink_to(outside, target_is_directory=True)
    before = _snapshot(outside)
    with pytest.raises(ValueError, match="output must not be a symlink"):
        _export(output, task_ids={1}, overwrite=True)
    assert output.is_symlink()
    assert _snapshot(outside) == before
    assert not (outside / "browsecomp_001").exists()


@pytest.mark.parametrize("overwrite", [False, True])
def test_export_refuses_task_directory_symlinks(
    tmp_path: Path, overwrite: bool
) -> None:
    outside = tmp_path / "outside"
    outside_task = _export(outside, limit=1)
    output = tmp_path / "public"
    output.mkdir()
    (output / "browsecomp_001").symlink_to(outside_task, target_is_directory=True)
    before = _snapshot(outside)
    with pytest.raises(ValueError, match="symlink"):
        _export(output, limit=1, overwrite=overwrite)
    assert _snapshot(outside) == before


def test_private_staging_round_trips_question_and_answer_literals(
    tmp_path: Path, invented_record: OfficialRow
) -> None:
    from browsecomp.runtime import prepare_task

    public = _export(tmp_path / "public", limit=1)
    before = _snapshot(public)
    private = prepare_task(public, tmp_path / "private", invented_record)
    instruction = (private / "instruction.md").read_text()
    assert instruction.startswith(invented_record.question + "\n\n")
    assert invented_record.answer not in instruction
    assert "/app/answer.txt" in instruction
    tree = ast.parse((private / "tests/test_outputs.py").read_text())
    literals = {
        target.id: ast.literal_eval(statement.value)
        for statement in tree.body
        if isinstance(statement, ast.Assign)
        for target in statement.targets
        if isinstance(target, ast.Name)
        and target.id in {"QUESTION", "EXPECTED_ANSWER_B64"}
    }
    assert literals["QUESTION"] == invented_record.question
    assert (
        base64.b64decode(literals["EXPECTED_ANSWER_B64"]).decode()
        == invented_record.answer
    )
    private_config = tomllib.loads((private / "task.toml").read_text())
    assert "BROWSECOMP_RUNTIME" not in private_config["environment"]["env"]
    assert private_config["verifier"]["environment_mode"] == "separate"
    assert not (private / "solution/reference_answer.txt").exists()
    agent_files = b"\n".join(_snapshot(private / "environment").values())
    assert invented_record.question.encode() not in agent_files
    assert invented_record.answer.encode() not in agent_files
    assert base64.b64encode(invented_record.answer.encode()) not in agent_files
    assert not (private / "environment/tests").exists()
    assert _snapshot(public) == before


def test_only_oracle_staging_receives_reference_answer(
    tmp_path: Path, invented_record: OfficialRow
) -> None:
    from browsecomp.runtime import prepare_task

    public = _export(tmp_path / "public", limit=1)
    private = prepare_task(public, tmp_path / "oracle", invented_record, oracle=True)
    assert (
        private / "solution/reference_answer.txt"
    ).read_bytes() == invented_record.answer.encode()
    assert not (public / "solution/reference_answer.txt").exists()
    assert invented_record.answer.encode() not in b"\n".join(
        _snapshot(private / "environment").values()
    )


def test_private_staging_rejects_mismatched_row_before_writing(
    tmp_path: Path, invented_record: OfficialRow
) -> None:
    from browsecomp.runtime import prepare_task

    public = _export(tmp_path / "public", limit=1)
    wrong_row = OfficialRow(1, invented_record.question, invented_record.answer)
    with pytest.raises(ValueError, match="selector"):
        prepare_task(public, tmp_path / "private", wrong_row)
    assert not (tmp_path / "private").exists()


def test_private_staging_rejects_symlinks_inside_scaffold(
    tmp_path: Path, invented_record: OfficialRow
) -> None:
    from browsecomp.runtime import prepare_task

    public = _export(tmp_path / "public", limit=1)
    outside = tmp_path / "outside.txt"
    outside.write_text("do not follow")
    (public / "environment/link.txt").symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        prepare_task(public, tmp_path / "private", invented_record)
    assert not (tmp_path / "private").exists()


def test_cli_parses_required_flags_and_stable_task_id_forms(tmp_path: Path) -> None:
    args = cli.build_parser().parse_args(
        [
            "--output-dir",
            str(tmp_path / "public"),
            "--task-ids",
            "browsecomp/browsecomp_003,1",
            "2",
            "--split",
            "parity",
            "--limit",
            "2",
            "--overwrite",
        ]
    )
    assert args.output_dir == tmp_path / "public"
    assert args.limit == 2 and args.split == "parity" and args.overwrite is True
    assert cli.parse_task_ids(args.task_ids) == {1, 2, 3}


def test_parity_cli_selects_historical_prefix_and_intersects_ids(
    tmp_path: Path,
) -> None:
    output = tmp_path / "parity"
    assert cli.main(["--output-dir", str(output), "--split", "parity"]) == 0
    assert {path.name for path in output.iterdir()} == {
        task_directory_name(index) for index in range(1, 31)
    }
    selected = tmp_path / "selected"
    assert (
        cli.main(
            [
                "--output-dir",
                str(selected),
                "--split",
                "parity",
                "--task-ids",
                "3,31,1",
                "--limit",
                "1",
            ]
        )
        == 0
    )
    assert [path.name for path in selected.iterdir()] == ["browsecomp_001"]
    disjoint = tmp_path / "disjoint"
    assert (
        cli.main(
            ["--output-dir", str(disjoint), "--split", "parity", "--task-ids", "31"]
        )
        == 1
    )
    assert not disjoint.exists()


@pytest.mark.parametrize("flag", [["--task-ids", "0"], ["--limit", "-1"]])
def test_invalid_cli_selection_creates_no_tasks(
    tmp_path: Path, flag: list[str]
) -> None:
    output = tmp_path / "invalid"
    assert cli.main(["--output-dir", str(output), *flag]) == 1
    assert not output.exists()


def test_export_help_does_not_import_runtime(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    original_import = builtins.__import__

    def guarded_import(
        name: str,
        globals: Mapping[str, object] | None = None,
        locals: Mapping[str, object] | None = None,
        fromlist: Sequence[str] | None = (),
        level: int = 0,
    ) -> object:
        if name in {"runtime", "browsecomp.runtime", "harbor"}:
            pytest.fail("Export help must not load the runtime")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    with pytest.raises(SystemExit) as result:
        cli.main(["--help"])
    assert result.value.code == 0
    help_text = capsys.readouterr().out
    for flag in ("--output-dir", "--limit", "--overwrite", "--task-ids", "--split"):
        assert flag in help_text


def test_runtime_help_needs_no_harbor_install_or_download(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from browsecomp import runtime

    def forbidden_runtime(*args: object, **kwargs: object) -> None:
        pytest.fail("Runtime --help must not require Harbor or load the dataset")

    monkeypatch.setattr(runtime, "_require_runtime", forbidden_runtime)
    monkeypatch.setattr(runtime, "load_official_rows", forbidden_runtime)
    with pytest.raises(SystemExit) as result:
        cli.main(["run", "--help"])
    assert result.value.code == 0
    assert "--csv-path" in capsys.readouterr().out
