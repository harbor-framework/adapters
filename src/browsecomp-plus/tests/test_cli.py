"""Offline regression coverage for migration entry points and data preparation."""

from collections.abc import Callable
from pathlib import Path
from typing import Any, cast
from unittest.mock import Mock

import pytest

from browsecomp_plus import main as cli
from datasets import Dataset


@pytest.fixture
def sample_dataset():
    return Dataset.from_list([{"query_id": str(index)} for index in range(40)])


def patch_generation(monkeypatch, dataset):
    monkeypatch.setattr(cli, "load_dataset", Mock(return_value=dataset))
    factory = Mock()
    factory.return_value.run.side_effect = lambda **kwargs: (
        len(factory.call_args.kwargs["dataset"]),
        0,
        len(factory.call_args.kwargs["dataset"]),
    )
    monkeypatch.setattr(cli, "BrowseCompPlusAdapter", factory)
    download = Mock(side_effect=AssertionError("Unexpected network download"))
    monkeypatch.setattr(cli, "snapshot_download", download)
    return factory, download


def test_default_output_is_relative_to_invocation_cwd(
    monkeypatch, tmp_path, sample_dataset
):
    factory, download = patch_generation(monkeypatch, sample_dataset)
    monkeypatch.chdir(tmp_path)
    cli.main(["--skip-download", "--limit", "1"])
    assert (
        factory.call_args.kwargs["output_dir"] == tmp_path / "datasets/browsecomp-plus"
    )
    download.assert_not_called()
    loader = cast(Mock, cli.load_dataset)
    loader.assert_called_once_with(
        cli.DATASET_REPO_ID, revision=cli.DATASET_REVISION, split="test"
    )


def test_parity_split_matches_the_archived_ids_instead_of_row_order(
    monkeypatch, tmp_path
):
    dataset = Dataset.from_list(
        [{"query_id": str(index)} for index in range(60, -1, -1)]
    )
    factory, _ = patch_generation(monkeypatch, dataset)
    cli.main(["--output-dir", str(tmp_path), "--skip-download", "--split", "parity"])
    parity_ids = list(factory.call_args.kwargs["dataset"]["query_id"])
    assert len(parity_ids) == 30
    assert parity_ids == list(reversed(cli.PARITY_QUERY_IDS))


def test_task_ids_and_limit_keep_dataset_order(monkeypatch, tmp_path, sample_dataset):
    factory, _ = patch_generation(monkeypatch, sample_dataset)
    cli.main(
        [
            "--output-dir",
            str(tmp_path),
            "--skip-download",
            "--task-ids",
            "8",
            "2",
            "--limit",
            "1",
            "--overwrite",
        ]
    )
    assert factory.call_args.kwargs["dataset"]["query_id"] == ["2"]
    factory.return_value.run.assert_called_once_with(overwrite=True)


def test_missing_task_ids_fail_before_download(monkeypatch, tmp_path, sample_dataset):
    _, download = patch_generation(monkeypatch, sample_dataset)
    with pytest.raises(ValueError, match="999"):
        cli.main(["--output-dir", str(tmp_path), "--task-ids", "2", "999"])
    download.assert_not_called()


def test_load_errors_are_not_reported_as_success(monkeypatch, tmp_path):
    monkeypatch.setattr(
        cli, "load_dataset", Mock(side_effect=OSError("dataset unavailable"))
    )
    with pytest.raises(OSError, match="dataset unavailable"):
        cli.main(["--output-dir", str(tmp_path), "--skip-download"])


def test_partial_generation_is_failure(monkeypatch, tmp_path, sample_dataset):
    factory, _ = patch_generation(monkeypatch, sample_dataset)
    factory.return_value.run.side_effect = None
    factory.return_value.run.return_value = (1, 0, 2)
    with pytest.raises(RuntimeError, match="generation incomplete"):
        cli.main(["--output-dir", str(tmp_path), "--skip-download", "--limit", "2"])


@pytest.mark.parametrize(
    "arguments", [["--limit", "-1"], ["--limit", "0"], ["--sample-size", "0"]]
)
def test_invalid_sizes_fail_before_loading(monkeypatch, arguments):
    loader = Mock()
    monkeypatch.setattr(cli, "load_dataset", loader)
    with pytest.raises(SystemExit) as error:
        cli.main(arguments)
    assert error.value.code == 2
    loader.assert_not_called()


def test_generation_downloads_only_bm25_using_sdk(monkeypatch, tmp_path):
    def fake_download(**kwargs):
        bm25 = Path(kwargs["local_dir"]) / "bm25"
        bm25.mkdir(parents=True)
        (bm25 / "segments_1").write_text("fixture")

    download = Mock(side_effect=fake_download)
    monkeypatch.setattr(cli, "snapshot_download", download)
    cli.prepare_data(tmp_path)
    download.assert_called_once_with(
        repo_id="Tevatron/browsecomp-plus-indexes",
        repo_type="dataset",
        revision=cli.INDEX_REVISION,
        allow_patterns=["bm25/*"],
        local_dir=tmp_path / "indices",
    )


def test_offline_index_reuse_and_partial_copy_fallback(monkeypatch, tmp_path):
    source = tmp_path / "source"
    (source / "bm25").mkdir(parents=True)
    (source / "bm25/segments_1").write_text("fixture")
    output = tmp_path / "output"
    (output / "indices").mkdir(parents=True)
    download = Mock(side_effect=AssertionError("Unexpected network download"))
    monkeypatch.setattr(cli, "snapshot_download", download)
    # Existing partial target forces symlink creation to fail and copy fallback.
    cli.prepare_data(output, indices_dir=source)
    assert (output / "indices/bm25/segments_1").read_text() == "fixture"
    download.assert_not_called()


def test_invalid_explicit_indices_are_not_silently_skipped(tmp_path):
    with pytest.raises(FileNotFoundError, match="non-empty bm25"):
        cli.prepare_data(
            tmp_path / "output", indices_dir=tmp_path / "missing", skip_download=True
        )


def test_empty_download_is_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "snapshot_download", Mock())
    with pytest.raises(FileNotFoundError, match="produced no index files"):
        cli.prepare_data(tmp_path)


def test_installed_package_has_agent_and_required_resources():
    from importlib.resources import files

    package = files("browsecomp_plus")
    assert package.joinpath("deep_research_agent.py").is_file()
    assert package.joinpath("install-deep-research-agent.sh.j2").is_file()
    assert package.joinpath("task-template/environment/Dockerfile").is_file()


def test_agent_installer_renders_and_uploads_packaged_template(tmp_path):
    import ast
    import asyncio
    from unittest.mock import AsyncMock

    pytest.importorskip("harbor")
    from browsecomp_plus.deep_research_agent import DeepResearchAgent

    agent = DeepResearchAgent(logs_dir=tmp_path, model_name="openai/gpt-4o")
    environment = Mock()
    environment.upload_file = AsyncMock()
    agent.exec_as_root = AsyncMock()
    asyncio.run(agent.install(environment))
    install_script = tmp_path / "install_deep_research_agent.sh"
    rendered = install_script.read_text()
    runner = rendered.split("<< 'RUNNER_EOF'\n", 1)[1].split("\nRUNNER_EOF", 1)[0]
    source = ast.parse(runner)
    request_builder = next(
        node
        for node in source.body
        if isinstance(node, ast.FunctionDef) and node.name == "build_request"
    )
    scope: dict[str, Any] = {"format_query": lambda query, template: query}
    exec(
        compile(
            ast.Module(body=[request_builder], type_ignores=[]), "<runner>", "exec"
        ),
        scope,
    )
    tools = Mock()
    tools.get_tool_definitions.return_value = []
    build_request: Callable[..., dict[str, Any]] = scope["build_request"]
    gpt5 = build_request("fixture", "gpt-5-mini", 10000, tools, temperature=0.0)
    assert gpt5["max_completion_tokens"] == 10000
    assert "max_tokens" not in gpt5
    assert "temperature" not in gpt5
    classic = build_request("fixture", "gpt-4o-mini", 10000, tools, temperature=0.0)
    assert classic["max_tokens"] == 10000
    assert classic["temperature"] == 0.0
    assert "{% raw %}" not in rendered
    environment.upload_file.assert_awaited_once_with(
        source_path=install_script,
        target_path="/installed-agent/install_deep_research_agent.sh",
    )
    agent.exec_as_root.assert_awaited_once()
