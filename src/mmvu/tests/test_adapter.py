from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest
from conftest import commit_all

from mmvu import catalog
from mmvu.adapter import GenerationOptions, MMVUAdapter, SelectionError
from mmvu.main import main
from mmvu.runtime.fetch_video import VideoError
from mmvu.storage import Dataset, DatasetError, file_checksums


def generate(checkout: Path, output: Path, **options) -> list[str]:
    return [path.name for path in MMVUAdapter(output, checkout, **options).run()]


def read_task(root: Path) -> dict:
    return tomllib.loads((root / "task.toml").read_text(encoding="utf-8"))


def test_shipped_video_index_covers_the_pinned_revision():
    index = json.loads(catalog.VIDEO_INDEX.read_text(encoding="utf-8"))
    assert index["revision"] == catalog.DATASET_REVISION
    assert len(index["videos"]) == 583
    assert all(len(entry["sha256"]) == 64 for entry in index["videos"].values())


def test_task_toml_isolates_the_verifier(checkout: Path, tmp_path: Path):
    generate(checkout, tmp_path / "out", options=GenerationOptions(judge="mock"))
    config = read_task(tmp_path / "out/validation-1")
    assert config["task"]["name"] == "mmvu/validation-1"
    assert config["artifacts"] == ["/workspace/response.txt"]
    assert config["agent"]["network_mode"] == "allowlist"
    assert config["verifier"]["environment_mode"] == "separate"
    assert config["verifier"]["environment"]["network_mode"] == "no-network"
    assert config["verifier"]["env"] == {"MMVU_JUDGE_MODE": "mock"}
    assert config["metadata"]["judge"] == "mock"


def test_instruction_embeds_the_upstream_prompt(checkout: Path, tmp_path: Path):
    generate(checkout, tmp_path / "out")
    text = (tmp_path / "out/validation-1/instruction.md").read_text("utf-8")
    prompt = (
        "Q: Synthetic question 1? It costs $5 {prompt}\n"
        "A: one\nB: two\nC: three\nD: four\nE: five\nEnd with $LETTER."
    )
    assert prompt in text
    assert "`frame_00.jpg` to `frame_31.jpg`" in text
    options = GenerationOptions(prompt="direct-output", frames=1)
    generate(checkout, tmp_path / "direct", options=options)
    text = (tmp_path / "direct/validation-0/instruction.md").read_text("utf-8")
    assert "Short answer only." in text
    assert "frame_0.jpg" in text


@pytest.mark.parametrize("media", ["remote", "local"])
def test_agent_side_never_holds_answer_or_annotations(
    checkout: Path, tmp_path: Path, video_dir: Path, media: str
):
    options = GenerationOptions(media=media)
    generate(checkout, tmp_path / "out", options=options, video_dir=video_dir)
    root = tmp_path / "out/validation-0"
    agent_files = [root / "instruction.md", *(root / "environment").rglob("*")]
    for path in agent_files:
        assert b"_MARKER" not in path.read_bytes(), path
    # Rationale and source links are not needed for scoring, so nothing has them.
    everything = b"".join(p.read_bytes() for p in root.rglob("*") if p.is_file())
    for marker in (b"RATIONALE", b"TEXTBOOK", b"KNOWLEDGE", b"SOURCE_URL"):
        assert marker + b"_MARKER" not in everything
    assert "ANSWER_MARKER" in (root / "solution/response.txt").read_text("utf-8")


def test_final_image_receives_frames_but_not_the_video(checkout: Path, tmp_path: Path):
    generate(checkout, tmp_path / "out")
    text = (tmp_path / "out/validation-0/environment/Dockerfile").read_text("utf-8")
    final = text.split("AS media", 1)[1].split("\nFROM ", 1)[1]
    copies = [line for line in final.splitlines() if line.startswith("COPY")]
    assert copies == ["COPY --from=media /media/frames /workspace/frames"]


def test_remote_media_ships_no_video(checkout: Path, tmp_path: Path):
    generate(checkout, tmp_path / "out")
    assert not list((tmp_path / "out").rglob("*.mp4"))
    spec = json.loads(
        (tmp_path / "out/validation-0/environment/video.json").read_text("utf-8")
    )
    assert f"/resolve/{catalog.DATASET_REVISION}/videos/Test/0.mp4" in spec["url"]
    assert len(spec["sha256"]) == 64


def test_local_media_reuses_one_download(
    checkout: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, video_dir: Path
):
    requested = []

    class Response:
        def __init__(self, data: bytes) -> None:
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self, _size: int) -> bytes:
            data, self.data = self.data, b""
            return data

    def urlopen(url: str, timeout: float):
        requested.append(url)
        name = url.split(f"{catalog.DATASET_REVISION}/", 1)[1]
        return Response((video_dir / name).read_bytes())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    options = GenerationOptions(media="local")
    cache = tmp_path / "fresh-cache"
    generate(checkout, tmp_path / "out", options=options, video_dir=cache)
    assert len(requested) == 2  # three questions, two videos
    assert len(list((tmp_path / "out").rglob("video.mp4"))) == 3


def test_failed_download_leaves_no_task(
    checkout: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def fail(*_args, **_kwargs):
        raise VideoError("offline")

    monkeypatch.setattr("mmvu.adapter.fetch", fail)
    options = GenerationOptions(media="local")
    with pytest.raises(VideoError):
        generate(checkout, tmp_path / "out", options=options, video_dir=tmp_path / "c")
    assert {p.name for p in (tmp_path / "out").iterdir()} == {".lock", "manifest.json"}


def test_real_judge_is_default(checkout: Path, tmp_path: Path):
    options = GenerationOptions(judge_base_url="https://judge.example.invalid/v1")
    generate(checkout, tmp_path / "out", options=options)
    config = read_task(tmp_path / "out/validation-0")
    verifier = config["verifier"]
    assert verifier["env"]["MMVU_JUDGE_MODE"] == "openai"
    assert verifier["env"]["MMVU_JUDGE_API_KEY"] == "${MMVU_JUDGE_API_KEY}"
    # Harbor refuses to start if the README names another variable.
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    assert "export MMVU_JUDGE_API_KEY=" in readme
    assert "OPENAI_API_KEY" not in readme
    assert verifier["environment"]["allowed_hosts"] == ["judge.example.invalid"]
    assert config["metadata"]["judge"] == "gpt-5.4-mini-2026-03-17"


@pytest.mark.parametrize(
    "values",
    [
        {"media": "cloud"},
        {"frames": 0},
        {"prompt": "short"},
        {"judge": "fake"},
        {"judge_base_url": "ftp://judge.example.invalid"},
        {"judge_base_url": "https://user:key@judge.example.invalid"},
        {"agent_network": "open"},
        {"allowed_hosts": ()},
    ],
)
def test_rejects_invalid_options(values: dict):
    with pytest.raises(ValueError):
        GenerationOptions(**values)


def test_selection(checkout: Path, tmp_path: Path):
    out = tmp_path / "out"
    assert generate(checkout, out / "a", limit=1) == ["validation-0"]
    names = generate(checkout, out / "b", question_type="multiple-choice")
    assert names == ["validation-1", "validation-2"]
    ids = ["validation_2", "validation-0", "validation-2"]
    assert generate(checkout, out / "c", task_ids=ids) == [
        "validation-2",
        "validation-0",
    ]
    with pytest.raises(SelectionError, match="unknown task IDs: validation_9"):
        generate(checkout, out / "d", task_ids=["validation_9"])
    with pytest.raises(SelectionError):
        generate(checkout, out / "e", limit=0)


def test_repeated_run_is_a_no_op_and_output_is_reproducible(
    checkout: Path, tmp_path: Path
):
    generate(checkout, tmp_path / "a")
    before = file_checksums(tmp_path / "a")
    assert generate(checkout, tmp_path / "a") == []
    generate(checkout, tmp_path / "b")
    assert file_checksums(tmp_path / "a") == before == file_checksums(tmp_path / "b")


def test_manifest_records_sources_and_checksums(checkout: Path, tmp_path: Path):
    generate(checkout, tmp_path / "out")
    text = (tmp_path / "out/manifest.json").read_text("utf-8")
    assert str(tmp_path) not in text
    manifest = json.loads(text)
    assert manifest["identity"]["source_commit"] == catalog.UPSTREAM_COMMIT
    assert manifest["identity"]["dataset_revision"] == catalog.DATASET_REVISION
    record = manifest["tasks"]["validation-0"]
    assert record["video"] == "videos/Test/0.mp4"
    assert record["files"] == file_checksums(tmp_path / "out/validation-0")


def test_failed_overwrite_keeps_the_old_task(
    checkout: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    out = tmp_path / "out"
    generate(checkout, out)
    before = file_checksums(out)

    def fail(self, catalog, question, output):
        (output / "partial.txt").write_text("partial")
        raise OSError("disk full")

    monkeypatch.setattr(MMVUAdapter, "build_task", fail)
    with pytest.raises(OSError, match="disk full"):
        generate(checkout, out, overwrite=True)
    assert file_checksums(out) == before


def test_interrupted_run_resumes(
    checkout: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    out = tmp_path / "out"
    original = MMVUAdapter.build_task

    def interrupt(self, catalog, question, output):
        original(self, catalog, question, output)
        if question.source_id == "validation_1":
            raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(MMVUAdapter, "build_task", interrupt)
        with pytest.raises(KeyboardInterrupt):
            generate(checkout, out)
    assert not (out / "validation-1").exists()
    assert generate(checkout, out) == ["validation-1", "validation-2"]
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
    out, options = tmp_path / "out", GenerationOptions(judge="mock")
    generate(checkout, out)
    original = MMVUAdapter.build_task

    def interrupt(self, catalog, question, output):
        if question.source_id == "validation_1":
            raise KeyboardInterrupt
        original(self, catalog, question, output)

    with monkeypatch.context() as patch:
        patch.setattr(MMVUAdapter, "build_task", interrupt)
        with pytest.raises(KeyboardInterrupt):
            generate(checkout, out, options=options, overwrite=True)
    assert generate(checkout, out, options=options) == ["validation-1", "validation-2"]
    generate(checkout, tmp_path / "clean", options=options)
    assert file_checksums(out) == file_checksums(tmp_path / "clean")


def test_interrupted_swap_restores_the_backup(checkout: Path, tmp_path: Path):
    out = tmp_path / "out"
    generate(checkout, out)
    before = file_checksums(out)
    (out / "validation-0").rename(out / ".mmvu-backup-0123--validation-0")
    assert generate(checkout, out) == []
    assert file_checksums(out) == before


def test_rejects_mixed_subsets_edits_and_other_options(checkout: Path, tmp_path: Path):
    out = tmp_path / "out"
    generate(checkout, out)
    with pytest.raises(DatasetError, match="outside this selection"):
        generate(checkout, out, limit=1)
    with pytest.raises(DatasetError, match="other options"):
        generate(checkout, out, options=GenerationOptions(frames=8))
    (out / "validation-0/instruction.md").write_text("edited")
    with pytest.raises(DatasetError, match="differs from the manifest"):
        generate(checkout, out)
    assert len(generate(checkout, out, overwrite=True)) == 3
    (tmp_path / "foreign/notes").mkdir(parents=True)
    with pytest.raises(DatasetError, match="without a manifest"):
        generate(checkout, tmp_path / "foreign")


def test_refuses_an_unpinned_or_changed_source(checkout: Path, tmp_path: Path):
    path = checkout / "data/validation.json"
    rows = json.loads(path.read_text("utf-8"))
    path.write_text(json.dumps(rows[:2]), encoding="utf-8")
    with pytest.raises(catalog.CatalogError, match="local changes"):
        generate(checkout, tmp_path / "out")
    commit = commit_all(checkout)
    with pytest.raises(catalog.CatalogError, match="expected MMVU"):
        generate(checkout, tmp_path / "out")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(catalog, "UPSTREAM_COMMIT", commit)
        with pytest.raises(catalog.CatalogError, match="questions, found"):
            generate(checkout, tmp_path / "out")


def test_command_line(checkout: Path, tmp_path: Path):
    base = ["--source-dir", str(checkout), "--output-dir", str(tmp_path / "out")]
    assert main([*base, "--limit", "1"]) == 0
    assert (tmp_path / "out/validation-0/task.toml").is_file()
    assert main([*base, "--task-ids", "unknown"]) == 2


def test_parity_sample_is_stable_and_stratified():
    from mmvu.adapter import parity_sample
    from mmvu.main import parse_args

    assert parse_args([]).judge == "openai"
    assert parse_args(["--judge", "mock"]).judge == "mock"
    questions = [
        catalog.Question(
            str(i),
            "multiple-choice" if i % 2 else "open-ended",
            "?",
            {},
            "A",
            str(i % 5),
            catalog.Video("path", "hash", 1),
        )
        for i in range(200)
    ]
    selected = parity_sample(questions)
    assert selected == parity_sample(questions[::-1])
    assert len({q.source_id for q in selected}) == 100
    for subject in range(5):
        for kind in ("multiple-choice", "open-ended"):
            assert (
                sum(
                    q.subject == str(subject) and q.question_type == kind
                    for q in selected
                )
                == 10
            )
