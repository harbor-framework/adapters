"""Unit tests for the BrickBench Harbor adapter and verifier logic."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tomllib
import types
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

from brick_bench.adapter import (
    CATEGORIES,
    ORACLE_SMOKE_TASK_IDS,
    PARITY_TASK_IDS,
    BrickBenchAdapter,
    render_instruction,
    sanitize_task_name,
    task_category,
)
from brick_bench.main import DEFAULT_OUTPUT_DIR, build_parser, main

TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "src" / "brick_bench" / "task-template"
GRADE_PY = TEMPLATE_DIR / "tests" / "grade.py"


def _load_grade_module():
    spec = importlib.util.spec_from_file_location("brickbench_grade_test", GRADE_PY)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_fake_upstream(root: Path, *, per_split: int = 100) -> tuple[Path, Path]:
    """Create a minimal synthetic upstream BrickAgent checkout and oracle dir."""
    repo = root / "BrickAgent"
    oracle = root / "oracle"

    prompt_tpl = (
        "Your task is to design a high-quality LEGO set depicting:\n"
        "{{ object_prompt }}\n"
        "{% if split == 'model' %}\n- Use **at most 400 pieces**.\n"
        "{% elif split == 'set' %}\n- Use **400–4000 pieces, inclusive**.\n"
        "{% elif split == 'alt-build' %}\n- Use only the supplied parts and colors.\n"
        "{% endif %}\n"
        "Deliver `build.py` and `model.mpd`.\n"
    )
    (repo / "scripts").mkdir(parents=True)
    (repo / "scripts" / "prompt.md").write_text(prompt_tpl, encoding="utf-8")

    inv = {"3001": {"red": 8, "blue": 6}}
    (repo / "benchmark" / "alt-build").mkdir(parents=True)
    (repo / "benchmark" / "alt-build" / "inventory.json").write_text(
        json.dumps(inv, indent=2) + "\n", encoding="utf-8"
    )

    split_prefixes = {"model": "model", "set": "set", "alt-build": "alt"}
    hf_splits = {"model": "model", "set": "set", "alt-build": "alt"}
    for split, prefix in split_prefixes.items():
        sdir = repo / "benchmark" / split
        sdir.mkdir(parents=True, exist_ok=True)
        tasks = []
        for idx in range(1, per_split + 1):
            tid = f"{prefix}-{idx:03d}"
            tasks.append(
                {
                    "id": tid,
                    "prompt": f"Build prompt for {tid}.",
                    "questions": [
                        {
                            "key": "root",
                            "question": f"Is {tid} recognizable?",
                            "kind": "entity",
                            "subtype": "whole",
                            "dependencies": [],
                        },
                        {
                            "key": "detail",
                            "question": f"Does {tid} have the requested color?",
                            "kind": "attribute",
                            "subtype": "color",
                            "dependencies": ["root"],
                        },
                    ],
                }
            )
            odir = oracle / "astra" / hf_splits[split] / tid
            odir.mkdir(parents=True, exist_ok=True)
            (odir / "build.py").write_text(
                f'"""Oracle for {tid}."""\ndef build():\n    return None\n',
                encoding="utf-8",
            )
        (sdir / "tasks.json").write_text(json.dumps(tasks, indent=2) + "\n", encoding="utf-8")

    return repo, oracle


def _install_fake_brickagent(monkeypatch, *, write_mpd: bytes, check_exc: Exception | None = None):
    """Install lightweight stub brickagent/bricknet modules in sys.modules for unit tests."""
    part = types.SimpleNamespace(stem="3001", color=4)
    graph = types.SimpleNamespace(components=[[0]], edges=[])

    brickagent_mod = types.ModuleType("brickagent")
    brickagent_mod.parts = lambda model: [part]
    brickagent_mod.attachments = lambda model: ()

    def _write(model, path):
        Path(path).write_bytes(write_mpd)
        return Path(path)

    def _check(model):
        if check_exc is not None:
            raise check_exc

    brickagent_mod.write = _write
    brickagent_mod.check = _check
    brickagent_mod.connections = lambda model: graph

    collision_mod = types.ModuleType("bricknet.collision")
    collision_mod.TAU = 1.0
    bricknet_mod = types.ModuleType("bricknet")
    bricknet_mod.collision = collision_mod

    monkeypatch.setitem(sys.modules, "brickagent", brickagent_mod)
    monkeypatch.setitem(sys.modules, "bricknet", bricknet_mod)
    monkeypatch.setitem(sys.modules, "bricknet.collision", collision_mod)
    return collision_mod


def test_task_category_and_name_sanitization():
    assert task_category("model-001") == CATEGORIES[0]
    assert task_category("model-010") == CATEGORIES[0]
    assert task_category("model-011") == CATEGORIES[1]
    assert task_category("alt-100") == CATEGORIES[9]
    assert sanitize_task_name("model-001") == "brickbench/model-001"
    assert sanitize_task_name("Alt_001/Test") == "brickbench/alt-001-test"
    with pytest.raises(ValueError):
        task_category("model-101")


def test_default_output_dir_and_limit_guard(tmp_path: Path):
    args = build_parser().parse_args([])
    assert args.output_dir == DEFAULT_OUTPUT_DIR
    assert args.output_dir.name == "brick-bench"
    assert args.output_dir.parent.name == "datasets"
    assert "src" not in args.output_dir.parts

    repo, oracle = _make_fake_upstream(tmp_path, per_split=10)
    for bad_limit in (0, -1):
        with pytest.raises(ValueError, match="positive"):
            BrickBenchAdapter(
                output_dir=tmp_path / "out",
                limit=bad_limit,
                repo_path=repo,
                oracle_dir=oracle,
            )


def test_generate_all_300_tasks_and_layout(tmp_path: Path):
    repo, oracle = _make_fake_upstream(tmp_path, per_split=100)
    out = tmp_path / "datasets" / "brick-bench"

    adapter = BrickBenchAdapter(
        output_dir=out,
        split="all",
        repo_path=repo,
        oracle_dir=oracle,
        overwrite=True,
    )
    generated = adapter.run()
    assert len(generated) == 300

    names: set[str] = set()
    for task_dir in generated:
        toml_data = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
        assert toml_data["version"] == "1.0"
        assert toml_data["artifacts"] == ["/work"]
        assert toml_data["verifier"]["environment_mode"] == "separate"
        assert toml_data["verifier"]["environment"]["gpus"] == 1
        assert toml_data["verifier"]["env"]["BRICKBENCH_VERIFY_TIMEOUT_SEC"] == "${BRICKBENCH_VERIFY_TIMEOUT_SEC:-300}"
        assert len(toml_data["task"]["authors"]) == 5
        names.add(toml_data["task"]["name"])

        split = toml_data["metadata"]["split"]
        instr = (task_dir / "instruction.md").read_text(encoding="utf-8")
        assert f"Build prompt for {task_dir.name}." in instr

        env_df = (task_dir / "environment" / "Dockerfile").read_text(encoding="utf-8")
        if split == "alt-build":
            assert "BRICKAGENT_SET=/opt/brickbench/inventory.json" in env_df
            assert (task_dir / "environment" / "inventory.json").is_file()
            assert (task_dir / "tests" / "inventory.json").is_file()
            assert "Use only the supplied parts and colors." in instr
        else:
            assert "BRICKAGENT_SET" not in env_df
            assert not (task_dir / "environment" / "inventory.json").exists()
            assert not (task_dir / "tests" / "inventory.json").exists()

        assert (task_dir / "solution" / "solve.sh").is_file()
        assert (task_dir / "solution" / "build.py").is_file()
        tests_df = (task_dir / "tests" / "Dockerfile").read_text(encoding="utf-8")
        assert "chmod 0600 /tests/task.json" in tests_df
        assert "chmod -R 0700 /opt/hf-cache" in tests_df
        assert "VERIFY_PYTHON_VERSION=\"3.14.7\"" in tests_df
        assert "BRICKAGENT_LDRAW=/opt/ldraw" in tests_df
        assert (task_dir / "tests" / "test.sh").is_file()
        assert (task_dir / "tests" / "grade.py").is_file()
        task_json = json.loads((task_dir / "tests" / "task.json").read_text(encoding="utf-8"))
        assert task_json["id"] == task_dir.name
        assert task_json["split"] == split
        assert len(task_json["questions"]) == 2

    assert len(names) == 300


def test_cli_splits_task_ids_limit_and_overwrite(tmp_path: Path):
    repo, oracle = _make_fake_upstream(tmp_path, per_split=100)

    out_parity = tmp_path / "parity"
    main(["--output-dir", str(out_parity), "--split", "parity", "--repo-path", str(repo), "--oracle-dir", str(oracle)])
    assert sorted(p.name for p in out_parity.iterdir()) == sorted(PARITY_TASK_IDS)
    assert len(PARITY_TASK_IDS) == 30

    out_smoke = tmp_path / "smoke"
    main(
        [
            "--output-dir",
            str(out_smoke),
            "--split",
            "oracle-smoke",
            "--repo-path",
            str(repo),
            "--oracle-dir",
            str(oracle),
        ]
    )
    assert sorted(p.name for p in out_smoke.iterdir()) == sorted(ORACLE_SMOKE_TASK_IDS)
    assert len(ORACLE_SMOKE_TASK_IDS) == 9

    out_filtered = tmp_path / "filtered"
    main(
        [
            "--output-dir",
            str(out_filtered),
            "--task-ids",
            "model-001",
            "set-011",
            "alt-021",
            "--limit",
            "2",
            "--repo-path",
            str(repo),
            "--oracle-dir",
            str(oracle),
        ]
    )
    assert sorted(p.name for p in out_filtered.iterdir()) == ["model-001", "set-011"]

    marker = out_filtered / "model-001" / "keep.txt"
    marker.write_text("keep", encoding="utf-8")
    main(
        [
            "--output-dir",
            str(out_filtered),
            "--task-ids",
            "model-001",
            "--repo-path",
            str(repo),
            "--oracle-dir",
            str(oracle),
        ]
    )
    assert marker.exists()

    main(
        [
            "--output-dir",
            str(out_filtered),
            "--task-ids",
            "model-001",
            "--overwrite",
            "--repo-path",
            str(repo),
            "--oracle-dir",
            str(oracle),
        ]
    )
    assert not marker.exists()


def test_render_instruction_strict_undefined():
    tpl = "Prompt: {{ object_prompt }} Split: {{ split }}\n"
    assert render_instruction(tpl, "A lighthouse", "model") == "Prompt: A lighthouse Split: model\n"


def test_grade_flatten_mpd_expands_submodels_and_color_16():
    grade = _load_grade_module()
    mpd = (
        "0 FILE main.ldr\n"
        "1 4 10 20 30 1 0 0 0 1 0 0 0 1 sub.ldr\n"
        "0 NOFILE\n"
        "0 FILE sub.ldr\n"
        "1 16 1 2 3 1 0 0 0 1 0 0 0 1 3001.dat\n"
        "1 14 0 0 0 1 0 0 0 1 0 0 0 1 3005.dat\n"
        "0 NOFILE"
    )
    flattened = grade.flatten_mpd(mpd, "test_model")
    lines = flattened.splitlines()
    assert lines[0] == "0 test_model"
    assert lines[1] == "0 Name: test_model.ldr"
    assert lines[2] == "1 4 11 22 33 1 0 0 0 1 0 0 0 1 3001.dat"
    assert lines[3] == "1 14 10 20 30 1 0 0 0 1 0 0 0 1 3005.dat"
    assert np.isfinite(1.0)


def test_grade_vqa_prompt_parse_and_dependency_gating():
    grade = _load_grade_module()
    task = {
        "id": "model-001",
        "split": "model",
        "prompt": "A red brick castle.",
        "questions": [
            {"key": "castle", "question": "Is there a castle?", "dependencies": []},
            {"key": "castle.color", "question": "Is the castle red?", "dependencies": ["castle"]},
            {"key": "flag", "question": "Is there a flag?", "dependencies": []},
        ],
    }

    sheet = grade.format_vqa_prompt(task)
    assert "A red brick castle." in sheet
    assert "1. Is there a castle?" in sheet
    assert "3. Is there a flag?" in sheet
    assert "End your reply with exactly 3 lines" in sheet

    reply = "Reasoning...\n1: no\n2: yes\n3: yes\n"
    verdicts = grade.parse_vqa_reply(task, reply)
    assert verdicts == {"castle": "no", "castle.color": "yes", "flag": "yes"}
    scores = grade.score_vqa(task, verdicts)
    assert scores["flat"] == pytest.approx(2 / 3)
    assert scores["gated"] == pytest.approx(1 / 3)

    assert grade.parse_vqa_reply(task, "1: yes\n2: yes\n") is None


def test_grade_resolve_local_model_dir(tmp_path: Path):
    grade = _load_grade_module()
    rev = "842da3794eaa0b77d5f08bae87a17459d91ff475"
    snap = tmp_path / "hub" / "models--google--gemma-4-31B-it" / "snapshots" / rev
    snap.mkdir(parents=True)
    (snap / "config.json").write_text("{}", encoding="utf-8")

    found = grade._resolve_local_model_dir("google/gemma-4-31B-it", rev, tmp_path)
    assert found == snap
    assert grade._resolve_local_model_dir("google/gemma-4-31B-it", "other", tmp_path) is None


def test_verify_workspace_enforces_mpd_geometry_and_setup_errors(tmp_path: Path, monkeypatch):
    grade = _load_grade_module()
    mpd_a = b"0 FILE main.ldr\n1 4 0 0 0 1 0 0 0 1 0 0 0 1 3001.dat\n"
    mpd_b = b"0 FILE main.ldr\n1 14 20 0 0 1 0 0 0 1 0 0 0 1 3005.dat\n"

    collision_mod = _install_fake_brickagent(monkeypatch, write_mpd=mpd_a)
    work = tmp_path / "work"
    work.mkdir()
    (work / "build.py").write_text("def build():\n    return object()\n", encoding="utf-8")
    (work / "model.mpd").write_bytes(mpd_b)
    ready = tmp_path / "ready"

    # Geometry mismatch -> completed agent failure (valid=False, error_kind="agent").
    report = grade.verify_workspace(work, "model", rebuilt_mpd=tmp_path / "rebuilt.mpd", ready_file=ready)
    assert ready.is_file()
    assert report["status"] == "completed"
    assert report["error_kind"] == "agent"
    assert report["valid"] is False
    assert report["mpd_geometry_reproduced"] is False
    assert any("does not match submitted model.mpd" in e for e in report["errors"])

    # Matching geometry -> valid=True.
    (work / "model.mpd").write_bytes(mpd_a)
    ok_report = grade.verify_workspace(work, "model", rebuilt_mpd=tmp_path / "rebuilt2.mpd")
    assert ok_report["status"] == "completed"
    assert ok_report["valid"] is True
    assert ok_report["error_kind"] is None

    # Bad TAU -> VerifierSetupError (verifier infrastructure failure, never scored 0.0).
    collision_mod.TAU = 0.5
    with pytest.raises(grade.VerifierSetupError, match="TAU=1.0"):
        grade.verify_workspace(work, "model")


def test_stage_workspace_rejects_escaping_and_dangling_symlinks(tmp_path: Path):
    grade = _load_grade_module()
    secret = tmp_path / "secret.json"
    secret.write_text('{"questions": ["hidden"]}', encoding="utf-8")

    # 1. Escaping symlink is rejected and never copied.
    work_escape = tmp_path / "work_escape"
    work_escape.mkdir()
    os.symlink(secret, work_escape / "leak.json")
    sandbox_escape = tmp_path / "sandbox_escape"
    errs = grade._stage_workspace(work_escape, sandbox_escape)
    assert any("Symlink escapes workspace" in e for e in errs)
    assert not (sandbox_escape / "leak.json").exists()

    # 2. Dangling symlink is rejected cleanly without crashing.
    work_dangling = tmp_path / "work_dangling"
    work_dangling.mkdir()
    os.symlink(work_dangling / "missing.py", work_dangling / "broken.py")
    sandbox_dangling = tmp_path / "sandbox_dangling"
    errs = grade._stage_workspace(work_dangling, sandbox_dangling)
    assert any("Dangling symlink" in e for e in errs)

    # 3. Safe internal symlink stays a symlink (not dereferenced as root).
    work_ok = tmp_path / "work_ok"
    work_ok.mkdir()
    (work_ok / "helper.py").write_text("X = 1\n", encoding="utf-8")
    os.symlink("helper.py", work_ok / "alias.py")
    sandbox_ok = tmp_path / "sandbox_ok"
    errs = grade._stage_workspace(work_ok, sandbox_ok)
    assert errs == []
    assert (sandbox_ok / "alias.py").is_symlink()


def test_grade_separates_verifier_error_from_invalid_build_and_timeouts(tmp_path: Path, monkeypatch):
    grade = _load_grade_module()
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "task.json").write_text(
        json.dumps({"id": "model-001", "split": "model", "prompt": "Test", "questions": []}),
        encoding="utf-8",
    )
    work_dir = tmp_path / "work"
    work_dir.mkdir()

    # 1. Missing verify interpreter -> verifier_error, exit 1, NO reward.json.
    log_missing_py = tmp_path / "log_missing_py"
    monkeypatch.setenv("BRICKBENCH_VERIFY_PYTHON", str(tmp_path / "does-not-exist-python"))
    rc = grade.grade(tests_dir=tests_dir, work_dir=work_dir, log_dir=log_missing_py)
    assert rc == 1
    assert not (log_missing_py / "reward.json").exists()
    rep = json.loads((log_missing_py / "verification.json").read_text(encoding="utf-8"))
    assert rep["status"] == "verifier_error"
    assert rep["error_kind"] == "verifier"

    # 2. Subprocess crash without writing report -> verifier_error, exit 1, NO reward.json.
    monkeypatch.setenv("BRICKBENCH_VERIFY_PYTHON", sys.executable)
    log_crash = tmp_path / "log_crash"
    with mock.patch.object(
        grade.subprocess,
        "run",
        return_value=types.SimpleNamespace(returncode=137, stdout="", stderr="Killed"),
    ):
        rc = grade.grade(tests_dir=tests_dir, work_dir=work_dir, log_dir=log_crash)
    assert rc == 1
    assert not (log_crash / "reward.json").exists()
    rep = json.loads((log_crash / "verification.json").read_text(encoding="utf-8"))
    assert rep["status"] == "verifier_error"

    # 3. Timeout BEFORE worker readiness -> verifier_error, exit 1, NO reward.json.
    log_startup_to = tmp_path / "log_startup_to"
    with mock.patch.object(
        grade.subprocess,
        "run",
        side_effect=grade.subprocess.TimeoutExpired(cmd=["python"], timeout=10),
    ):
        rc = grade.grade(tests_dir=tests_dir, work_dir=work_dir, log_dir=log_startup_to)
    assert rc == 1
    assert not (log_startup_to / "reward.json").exists()
    rep = json.loads((log_startup_to / "verification.json").read_text(encoding="utf-8"))
    assert rep["status"] == "verifier_error"

    # 4. Timeout AFTER worker readiness -> agent_timeout, exit 0, reward.json = 0.0.
    log_agent_to = tmp_path / "log_agent_to"

    def _timeout_after_ready(cmd, **kwargs):
        ready_idx = cmd.index("--ready-file") + 1
        Path(cmd[ready_idx]).write_text("ready\n", encoding="utf-8")
        # Also verify LDraw + Mesa env vars are passed to the worker subprocess.
        assert kwargs["env"]["BRICKAGENT_LDRAW"] == "/opt/ldraw"
        assert kwargs["env"]["EGL_PLATFORM"] == "surfaceless"
        assert kwargs["env"]["LIBGL_ALWAYS_SOFTWARE"] == "1"
        raise grade.subprocess.TimeoutExpired(cmd=cmd, timeout=10)

    with mock.patch.object(grade.subprocess, "run", side_effect=_timeout_after_ready):
        rc = grade.grade(tests_dir=tests_dir, work_dir=work_dir, log_dir=log_agent_to)
    assert rc == 0
    reward = json.loads((log_agent_to / "reward.json").read_text(encoding="utf-8"))
    assert reward["reward"] == 0.0
    assert reward["valid"] == 0.0
    rep = json.loads((log_agent_to / "verification.json").read_text(encoding="utf-8"))
    assert rep["status"] == "agent_timeout"
    assert rep["error_kind"] == "agent"

    # 5. Completed invalid build (escaping symlink) -> exit 0, reward.json = 0.0.
    work_bad = tmp_path / "work_bad"
    work_bad.mkdir()
    os.symlink(tests_dir / "task.json", work_bad / "steal.json")
    log_invalid = tmp_path / "log_invalid"
    rc = grade.grade(tests_dir=tests_dir, work_dir=work_bad, log_dir=log_invalid)
    assert rc == 0
    reward = json.loads((log_invalid / "reward.json").read_text(encoding="utf-8"))
    assert reward["reward"] == 0.0
    assert reward["valid"] == 0.0


def test_run_vqa_judge_hub_fallback_passes_cache_dir_and_none_token(tmp_path: Path, monkeypatch):
    grade = _load_grade_module()
    captured_proc: dict = {}
    captured_model: dict = {}

    class _FakeInputs(dict):
        def to(self, device):
            return self

    class _FakeProcessor:
        @classmethod
        def from_pretrained(cls, model_id, **kwargs):
            captured_proc["model_id"] = model_id
            captured_proc.update(kwargs)
            return cls()

        def apply_chat_template(self, conversations, **kwargs):
            return _FakeInputs({"input_ids": np.zeros((1, 2), dtype=int)})

        def batch_decode(self, tokens, skip_special_tokens=True):
            return ["1: yes"]

    class _FakeModel:
        device = "cpu"

        @classmethod
        def from_pretrained(cls, model_id, **kwargs):
            captured_model["model_id"] = model_id
            captured_model.update(kwargs)
            return cls()

        def generate(self, **kwargs):
            return np.zeros((1, 4), dtype=int)

    class _FakeInferenceMode:
        def __enter__(self):
            return None

        def __exit__(self, *args):
            return False

    fake_torch = types.ModuleType("torch")
    fake_torch.inference_mode = _FakeInferenceMode

    fake_pil_image = types.ModuleType("PIL.Image")

    class _FakeImg:
        def convert(self, mode):
            return self

    fake_pil_image.open = lambda p: _FakeImg()
    fake_pil = types.ModuleType("PIL")
    fake_pil.Image = fake_pil_image

    fake_transformers = types.ModuleType("transformers")
    fake_transformers.AutoProcessor = _FakeProcessor
    fake_transformers.AutoModelForMultimodalLM = _FakeModel

    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "PIL", fake_pil)
    monkeypatch.setitem(sys.modules, "PIL.Image", fake_pil_image)
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)

    empty_cache = tmp_path / "hf_cache"
    empty_cache.mkdir()
    monkeypatch.setenv("BRICKBENCH_HF_CACHE_DIR", str(empty_cache))
    monkeypatch.setenv("HF_TOKEN", "")

    views = [tmp_path / f"v_{i}.png" for i in range(8)]
    task = {
        "id": "model-001",
        "prompt": "A test brick.",
        "questions": [{"key": "b", "question": "Is there a brick?", "dependencies": []}],
    }
    reply, source = grade.run_vqa_judge(task, views, "google/gemma-4-31B-it", "rev123")
    assert reply == "1: yes"
    assert source == "hub:google/gemma-4-31B-it@rev123"
    assert captured_proc["cache_dir"] == str(empty_cache)
    assert captured_proc["token"] is None
    assert captured_model["cache_dir"] == str(empty_cache)
    assert captured_model["token"] is None
