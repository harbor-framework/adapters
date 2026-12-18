"""The real-world pilot tooling (scripts/real_pilot/, scripts/fetch_case.py), on the CPU.

Without a GPU, a scorer or the released data: fake checkouts and data roots from
conftest, the recorded scorer outputs under fixtures/, and tiny generated worlds. Tests
that need numpy, ffmpeg, bash, huggingface_hub or a real 4DCodeBench checkout
(HARBOR_4DCODEBENCH_UPSTREAM) are skipped without them.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import add_case
from harbor_4dcodebench.adapter import Harbor4DCodeBenchAdapter, task_id_for
from harbor_4dcodebench.rewards import convert

ADAPTER = Path(__file__).resolve().parents[1]
PILOT = ADAPTER / "scripts" / "real_pilot"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
BASH = shutil.which("bash")


def load_script(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_sums(home: Path) -> None:
    files = sorted(p for top in ("cases", "data", "provenance") if (home / top).is_dir()
                   for p in (home / top).rglob("*") if p.is_file())
    (home / "SHA256SUMS").write_text("".join(f"{sha256(p)}  {p.relative_to(home).as_posix()}\n" for p in files),
                                     encoding="utf-8")


@pytest.fixture
def real_task(fake_repo: Path, tmp_path: Path) -> tuple[Path, Path]:
    """A generated real task from the fake checkout, and the data home with its SHA256SUMS."""
    add_case(fake_repo, "real", "abc_130k_01_dual_arm_robotic")
    write_sums(fake_repo)
    [task] = Harbor4DCodeBenchAdapter(tmp_path / "datasets", repo=fake_repo, split="real").run()
    return task, fake_repo


# -- check_task.py ----------------------------------------------------------------------------

@pytest.fixture
def check_task():
    return load_script(PILOT / "check_task.py", "_check_task")


def run_check_task(check_task, task: Path, home: Path, repo: Path, tmp_path: Path) -> dict:
    report = tmp_path / "report.json"
    check_task.main(["--task", str(task), "--upstream", str(repo), "--data-home", str(home), "--json", str(report)])
    return json.loads(report.read_text(encoding="utf-8"))


def test_check_task_passes_a_generated_real_task(check_task, real_task, tmp_path):
    task, home = real_task
    report = run_check_task(check_task, task, home, home, tmp_path)
    assert report["problems"] == [] and report["passed"]
    assert report["agent_side_files"] == ["Dockerfile", "docker-compose.yaml", "input/reference.mp4",
                                          "task/TASK.md", "task/render-settings.md", "task/world-format.md"]
    assert len(report["verifier_bench_files"]) == 9


def test_check_task_catches_private_data_on_the_agent_side(check_task, real_task, tmp_path):
    task, home = real_task
    shutil.copyfile(task / "tests/bench/data/real/abc_130k_01_dual_arm_robotic/estimates/depth.h5",
                    task / "environment/task/notes.bin")
    problems = run_check_task(check_task, task, home, home, tmp_path)["problems"]
    assert any(p.startswith("leakage: private content on the agent side") and "task/notes.bin" in p for p in problems)
    assert any(p.startswith("agent side: unexpected") for p in problems)


def test_check_task_catches_changed_verifier_data_and_code(check_task, real_task, tmp_path):
    task, home = real_task
    (task / "tests/bench/data/real/abc_130k_01_dual_arm_robotic/annotation/dynamic_mask.npz").write_bytes(b"other")
    with (task / "tests/rewards.py").open("a", encoding="utf-8") as handle:
        handle.write("# changed\n")
    problems = run_check_task(check_task, task, home, home, tmp_path)["problems"]
    assert any("annotation/dynamic_mask.npz differs from SHA256SUMS" in p for p in problems)
    assert "verifier side: rewards.py is not the adapter's" in problems


def test_check_task_catches_a_missing_estimate_and_a_wrong_oracle(check_task, real_task, tmp_path):
    task, home = real_task
    (task / "tests/bench/data/real/abc_130k_01_dual_arm_robotic/estimates/flow.h5").unlink()
    (task / "solution/solve.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    problems = run_check_task(check_task, task, home, home, tmp_path)["problems"]
    assert any("missing ['bench/data/real/abc_130k_01_dual_arm_robotic/estimates/flow.h5']" in p for p in problems)
    assert "solution: solve.sh is not the unresolved oracle" in problems


# -- stage_submission.py ------------------------------------------------------------------------

@pytest.fixture
def stage_submission():
    return load_script(PILOT / "stage_submission.py", "_stage_submission")


def fake_submission(root: Path) -> Path:
    (root / "world/meshes").mkdir(parents=True)
    (root / "world/dynamics").mkdir()
    (root / "world/camera.json").write_text('{"intrinsics": [], "extrinsic": []}\n', encoding="utf-8")
    (root / "world/render.mp4").write_bytes(b"video")
    (root / "world/meshes/1.npz").write_bytes(b"mesh")
    (root / "world/dynamics/cube.npz").write_bytes(b"dyn")
    (root / "solution").mkdir()
    (root / "solution/build.sh").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
    (root / "SMOKE_SUBMISSION.json").write_text("{}\n", encoding="utf-8")   # a label, not submitted
    return root


def test_stage_submission_changes_only_the_oracle(stage_submission, real_task, tmp_path):
    task, _ = real_task
    submission = fake_submission(tmp_path / "smoke")
    staged = stage_submission.stage(task, submission, "smoke", tmp_path / "staged")
    assert staged.name == f"{task.name}-diag-smoke"
    for top in ("environment", "tests"):
        assert stage_submission.tree(staged / top) == stage_submission.tree(task / top)
    original = (task / "task.toml").read_text(encoding="utf-8").splitlines()
    changed = (staged / "task.toml").read_text(encoding="utf-8").splitlines()
    assert [line for line in changed if line not in original] == [
        f'name = "4dcodebench/{task.name}-diag-smoke"', 'diagnostic_submission = "smoke"']
    assert [line for line in original if line not in changed] == [f'name = "4dcodebench/{task.name}"']
    record = json.loads((tmp_path / "staged" / f"{staged.name}.STAGED.json").read_text(encoding="utf-8"))
    assert sorted(record["submitted_files"]) == ["solution/build.sh", "world/camera.json", "world/dynamics/cube.npz",
                                                 "world/meshes/1.npz", "world/render.mp4"]
    assert not (staged / "solution/submission/SMOKE_SUBMISSION.json").exists()


def test_a_read_only_submission_is_staged_writable(stage_submission, real_task, tmp_path):
    """A frozen read-only submission once made Harbor's `docker cp` fail and gave the verifier
    a partial world; the staged copy must be owner-writable, with the same bytes."""
    import stat
    task, _ = real_task
    submission = fake_submission(tmp_path / "frozen")
    for path in sorted(submission.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        path.chmod(stat.S_IMODE(path.stat().st_mode) & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    try:
        staged = stage_submission.stage(task, submission, "frozen", tmp_path / "staged")
        copy = staged / "solution" / "submission"
        for path in [copy, *copy.rglob("*")]:
            assert path.stat().st_mode & stat.S_IWUSR, path
        delivered = {f"{top}/{rel}": digest for top in ("world", "solution")
                     for rel, digest in stage_submission.tree(copy / top).items()}
        assert delivered == stage_submission.submission_files(submission)
    finally:
        for path in [submission, *submission.rglob("*")]:
            path.chmod(stat.S_IMODE(path.stat().st_mode) | stat.S_IWUSR)


@pytest.mark.skipif(BASH is None, reason="needs bash")
@pytest.mark.parametrize("variant", ["smoke", "empty"])
def test_staged_solve_sh_delivers_the_submission_as_is(stage_submission, real_task, tmp_path, variant):
    task, _ = real_task
    submission = fake_submission(tmp_path / "sub") if variant == "smoke" else (tmp_path / "sub")
    submission.mkdir(exist_ok=True)
    staged = stage_submission.stage(task, submission, variant, tmp_path / "staged")
    root = tmp_path / "container"
    (root / "workspace/world").mkdir(parents=True)
    (root / "workspace/world/stale.txt").write_text("from an earlier attempt", encoding="utf-8")
    shutil.copytree(staged / "solution", root / "solution")
    script = (root / "solution/solve.sh").read_text(encoding="utf-8")
    posix = root.as_posix()
    if re.match(r"^[A-Za-z]:/", posix):               # Git Bash on Windows
        posix = "/" + posix[0].lower() + posix[2:]
    script = re.sub(r"(?<=\s)/(solution|workspace)/", lambda m: f"{posix}/{m.group(1)}/", script)
    result = subprocess.run([BASH, "-c", script], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert f"diagnostic: submitted the {variant} submission" in result.stdout
    delivered = {f"{top}/{rel}": digest for top in ("world", "solution")
                 for rel, digest in stage_submission.tree(root / "workspace" / top).items()}
    assert delivered == stage_submission.submission_files(submission)


# -- verify_pair.py and aggregate_pilot.py --------------------------------------------------------

@pytest.fixture
def verify_pair():
    return load_script(PILOT / "verify_pair.py", "_verify_pair")


def fake_pair(tmp_path: Path, fixture: str = "b01") -> tuple[Path, Path, Path]:
    """A submission, an original run dir and a Harbor trial dir built from recorded scorer outputs."""
    submission = fake_submission(tmp_path / "submission")
    files = {f"{top}/{p.relative_to(submission / top).as_posix()}": sha256(p)
             for top in ("world", "solution") for p in sorted((submission / top).rglob("*")) if p.is_file()}
    original = tmp_path / "original"
    shutil.copytree(FIXTURES / fixture / "original", original / "results")
    for when in ("before", "after"):
        (original / f"workspace.{when}.json").write_text(json.dumps(files), encoding="utf-8")
    trial = tmp_path / "trial"
    shutil.copytree(FIXTURES / fixture / "harbor", trial / "verifier/4dcodebench/results")
    (trial / "verifier/4dcodebench/results/harbor_reward.json").unlink()
    for top in ("world", "solution"):
        shutil.copytree(submission / top, trial / "artifacts/workspace" / top)
    (trial / "agent").mkdir()
    (trial / "agent/oracle.txt").write_text("diagnostic: submitted the smoke submission of real/x\n", encoding="utf-8")
    (trial / "result.json").write_text(json.dumps({"exception_info": None}), encoding="utf-8")
    reward = json.loads((trial / "verifier/4dcodebench/results/reward.json").read_text(encoding="utf-8"))
    detail = json.loads((trial / "verifier/4dcodebench/results/reward.detail.json").read_text(encoding="utf-8"))
    rewards, record = convert(reward, detail)
    (trial / "verifier/reward.json").write_text(json.dumps(rewards), encoding="utf-8")
    (trial / "verifier/4dcodebench_readings.json").write_text(json.dumps(record | {"case": "real/x"}), encoding="utf-8")
    return submission, original, trial


def run_verify(verify_pair, submission, original, trial, tmp_path) -> dict:
    out = tmp_path / "verify.json"
    verify_pair.main(["--case", "real/x", "--variant", "smoke", "--submission", str(submission),
                      "--original", str(original), "--trial", str(trial), "--json", str(out)])
    return json.loads(out.read_text(encoding="utf-8"))


@pytest.mark.parametrize("fixture", ["b01", "b09", "s02"])
def test_verify_pair_passes_recorded_agreeing_outputs(verify_pair, tmp_path, fixture):
    report = run_verify(verify_pair, *fake_pair(tmp_path, fixture), tmp_path)
    assert report["passed"], report["checks"]
    assert "reference" in report["detail_keys_differing"]     # the mount path differs, as recorded


def test_verify_pair_fails_on_a_numeric_difference(verify_pair, tmp_path):
    submission, original, trial = fake_pair(tmp_path)
    path = trial / "verifier/4dcodebench/results/reward.json"
    reward = json.loads(path.read_text(encoding="utf-8"))
    reward["semantic_tips"] = reward["semantic_tips"] - 1e-12
    path.write_text(json.dumps(reward), encoding="utf-8")
    checks = run_verify(verify_pair, submission, original, trial, tmp_path)["checks"]
    assert checks["exact_agreement"] and checks["reward_conversion"]


def test_verify_pair_fails_when_the_sides_saw_different_bytes(verify_pair, tmp_path):
    submission, original, trial = fake_pair(tmp_path)
    (trial / "artifacts/workspace/world/render.mp4").write_bytes(b"another video")
    (original / "workspace.after.json").write_text("{}", encoding="utf-8")
    checks = run_verify(verify_pair, submission, original, trial, tmp_path)["checks"]
    assert checks["same_submission_harbor"] and checks["same_submission_original"]
    assert not checks["exact_agreement"]


def test_verify_pair_fails_on_a_harbor_exception_or_missing_report(verify_pair, tmp_path):
    submission, original, trial = fake_pair(tmp_path)
    (trial / "result.json").write_text(json.dumps({"exception_info": {"type": "X"}}), encoding="utf-8")
    (trial / "agent/oracle.txt").write_text("nothing\n", encoding="utf-8")
    checks = run_verify(verify_pair, submission, original, trial, tmp_path)["checks"]
    assert len(checks["harbor_trial"]) == 2


def fake_agent_trial(trial: Path, agent: str = "codex", model: str = "openai/m", exception=None) -> None:
    """Turn fake_pair's diagnostic trial into a real agent's trial of the normal task."""
    shutil.rmtree(trial / "agent")
    (trial / "agent").mkdir()
    (trial / "agent/codex.txt").write_text('{"type":"turn.completed"}\n', encoding="utf-8")
    rewards = json.loads((trial / "verifier/reward.json").read_text(encoding="utf-8"))
    (trial / "result.json").write_text(json.dumps({
        "task_name": "4dcodebench/real-x",
        "config": {"task": {"path": "/d/datasets/4dcodebench/real-x"}, "agent": {"name": agent, "model_name": model}},
        "agent_info": {"name": agent, "version": "0.172.0"},
        "agent_result": {"n_input_tokens": 10, "n_output_tokens": 2},
        "verifier_result": {"rewards": rewards},
        "exception_info": exception,
    }), encoding="utf-8")


def run_verify_agent(verify_pair, submission, original, trial, tmp_path, *extra) -> dict:
    out = tmp_path / "verify-agent.json"
    verify_pair.main(["--case", "real/x", "--variant", "codex-a1", "--submission", str(submission),
                      "--original", str(original), "--trial", str(trial), "--json", str(out),
                      "--mode", "agent", "--agent", "codex", "--model", "openai/m", *extra])
    return json.loads(out.read_text(encoding="utf-8"))


def test_verify_pair_agent_mode_passes_a_real_agent_trial(verify_pair, tmp_path):
    submission, original, trial = fake_pair(tmp_path)
    fake_agent_trial(trial)
    report = run_verify_agent(verify_pair, submission, original, trial, tmp_path)
    assert report["passed"], report["checks"]
    assert report["agent_trial"]["agent_version"] == "0.172.0"
    assert report["agent_trial"]["agent_completed_without_exception"] is True


def test_verify_pair_diagnostic_mode_still_rejects_an_agent_trial(verify_pair, tmp_path):
    submission, original, trial = fake_pair(tmp_path)
    fake_agent_trial(trial)
    checks = run_verify(verify_pair, submission, original, trial, tmp_path)["checks"]
    assert checks["harbor_trial"] == ["the staged solve.sh did not report the submission (agent/*.txt)"]


def test_verify_pair_agent_mode_records_an_agent_timeout_without_failing(verify_pair, tmp_path):
    submission, original, trial = fake_pair(tmp_path)
    fake_agent_trial(trial, exception={"exception_type": "AgentTimeoutError", "exception_message": "t"})
    report = run_verify_agent(verify_pair, submission, original, trial, tmp_path)
    assert report["passed"], report["checks"]
    assert report["agent_trial"]["exception_type"] == "AgentTimeoutError"
    assert report["agent_trial"]["agent_completed_without_exception"] is False


def test_verify_pair_agent_mode_fails_on_wrong_agent_model_diag_task_or_no_reward(verify_pair, tmp_path):
    submission, original, trial = fake_pair(tmp_path)
    fake_agent_trial(trial, agent="oracle", model="openai/other", exception={"exception_type": "X"})
    result = json.loads((trial / "result.json").read_text(encoding="utf-8"))
    result["task_name"] = "4dcodebench/real-x-diag-smoke"
    result["verifier_result"]["rewards"] = {"dynamic_iou": 0.0}
    (trial / "result.json").write_text(json.dumps(result), encoding="utf-8")
    checks = run_verify_agent(verify_pair, submission, original, trial, tmp_path)["checks"]
    assert len(checks["harbor_trial"]) == 4          # agent, model, diag task, rewards mismatch
    (trial / "verifier/reward.json").unlink()
    checks = run_verify_agent(verify_pair, submission, original, trial, tmp_path)["checks"]
    assert any("no verifier reward" in p for p in checks["harbor_trial"])


def test_verify_pair_agent_mode_accepts_an_import_path_agent(verify_pair, tmp_path):
    submission, original, trial = fake_pair(tmp_path)
    path = "harbor_4dcodebench.codex_workspace_write:CodexWorkspaceWrite"
    fake_agent_trial(trial)
    result = json.loads((trial / "result.json").read_text(encoding="utf-8"))
    result["config"]["agent"]["name"] = path
    (trial / "result.json").write_text(json.dumps(result), encoding="utf-8")
    assert run_verify_agent(verify_pair, submission, original, trial, tmp_path)["checks"]["harbor_trial"]
    report = run_verify_agent(verify_pair, submission, original, trial, tmp_path, "--agent-config-name", path)
    assert report["passed"], report["checks"]


def test_verify_pair_agent_mode_requires_the_agent_name(verify_pair, tmp_path):
    submission, original, trial = fake_pair(tmp_path)
    with pytest.raises(SystemExit):
        verify_pair.main(["--case", "real/x", "--variant", "v", "--submission", str(submission),
                          "--original", str(original), "--trial", str(trial), "--mode", "agent"])


def test_aggregate_never_reports_an_unfinished_case_as_passed(verify_pair, tmp_path):
    aggregate = load_script(PILOT / "aggregate_pilot.py", "_aggregate_pilot")
    out = tmp_path / "out"
    case_dir = out / "cases" / "x"
    case_dir.mkdir(parents=True)
    pair_root = tmp_path / "pair"
    pair_root.mkdir()
    report = run_verify(verify_pair, *fake_pair(pair_root), pair_root)
    (case_dir / "verify-smoke.json").write_text(json.dumps(report), encoding="utf-8")
    stages = ["integrity", "task", "submissions", "origdata", "original-smoke", "harbor-smoke", "verify-smoke",
              "postcheck", "done"]
    for stage in stages:
        (case_dir / f"{stage}.ok").write_text("ok", encoding="utf-8")
    assert aggregate.main(["--out", str(out), "--cases", "real/x", "--variants", "smoke"]) == 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["pairs_passed"] == "1/1" and summary["coverage"]["dynamic_iou"] == ["number"]
    (case_dir / "postcheck.ok").unlink()
    assert aggregate.main(["--out", str(out), "--cases", "real/x", "--variants", "smoke"]) == 1
    assert aggregate.main(["--out", str(out), "--cases", "real/x", "--variants", "smoke empty"]) == 1


# -- lib.sh ---------------------------------------------------------------------------------------

@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_lib_task_id_matches_the_adapter(tmp_path):
    env = tmp_path / "pilot.env"
    env.write_text("OUT=/tmp/out\n", encoding="utf-8")
    keys = ["real/abc_130k_01_dual_arm_robotic", "real/phys101_01_solid_object_dropped", "synthetic/B_01"]
    lib = (PILOT / "lib.sh").as_posix()
    if re.match(r"^[A-Za-z]:/", lib):
        lib = "/" + lib[0].lower() + lib[2:]
    command = f"source '{lib}'; " + "; ".join(f"task_id '{key}'" for key in keys)
    result = subprocess.run([BASH, "-c", command], capture_output=True, text=True, check=True,
                            env={**os.environ, "PILOT_ENV": env.as_posix() if os.name != "nt"
                                 else "/" + env.as_posix()[0].lower() + env.as_posix()[2:]})
    assert result.stdout.split() == [task_id_for(*key.split("/")) for key in keys]


# -- smoke_world.py and check_submission.py -------------------------------------------------------

needs_world_tools = pytest.mark.skipif(not HAS_FFMPEG or importlib.util.find_spec("numpy") is None,
                                       reason="needs numpy and ffmpeg/ffprobe")


@needs_world_tools
def test_smoke_world_is_a_consistent_world(tmp_path):
    import numpy as np

    smoke = load_script(PILOT / "smoke_world.py", "_smoke_world")
    assert smoke.main(["--frames", "6", "--width", "96", "--height", "64", "--fps", "25/1",
                       "--out", str(tmp_path / "sub")]) == 0
    world = tmp_path / "sub/world"
    assert sorted(p.relative_to(world).as_posix() for p in world.rglob("*") if p.is_file()) == [
        "camera.json", "dynamics/cube.npz", "meshes/1.npz", "meshes/2.npz", "render.mp4"]
    assert smoke.probe(world / "render.mp4") == (6, 96, 64, "25/1")
    with np.load(world / "dynamics/cube.npz") as dyn, np.load(world / "meshes/2.npz") as cube, \
            np.load(world / "meshes/1.npz") as wall:
        assert dyn["pos"].dtype == np.float32 and dyn["pos"].shape == (6, 8, 3)
        assert dyn["ids"].tolist() == [2] and dyn["ids"].dtype == np.uint16 and dyn["faces"].dtype == np.int32
        for t in range(6):
            assert np.array_equal(cube[f"vertices_{t:04d}"], dyn["pos"][t])
            assert np.array_equal(wall[f"vertices_{t:04d}"], wall["vertices_0000"])
        assert not np.array_equal(dyn["pos"][0], dyn["pos"][5])
    camera = json.loads((world / "camera.json").read_text(encoding="utf-8"))
    assert camera["intrinsics"][0][2] == 48 and camera["intrinsics"][1][2] == 32
    build = (tmp_path / "sub/solution/build.sh").read_text(encoding="utf-8")
    assert "DIAGNOSTIC SMOKE SUBMISSION" in build and "--frames 6 --width 96 --height 64 --fps 25/1" in build
    assert sorted(p.name for p in (tmp_path / "sub/solution").iterdir()) == ["build.sh", "smoke_world.py"]


@needs_world_tools
def test_smoke_world_passes_the_upstream_checker_and_gates(upstream, tmp_path):
    smoke = load_script(PILOT / "smoke_world.py", "_smoke_world")
    check = load_script(PILOT / "check_submission.py", "_check_submission")
    smoke.main(["--frames", "8", "--width", "128", "--height", "72", "--fps", "30/1", "--out", str(tmp_path / "sub")])
    reference = tmp_path / "reference.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=128x72:rate=30",
                    "-frames:v", "8", "-pix_fmt", "yuv420p", str(reference)], check=True)
    args = ["--upstream", str(upstream), "--reference", str(reference), "--json", str(tmp_path / "r.json")]
    assert check.main(["--workspace", str(tmp_path / "sub"), *args]) == 0
    (tmp_path / "empty").mkdir()
    assert check.main(["--workspace", str(tmp_path / "empty"), "--expect-closed", *args]) == 0
    assert check.main(["--workspace", str(tmp_path / "empty"), *args]) == 1
    # a frame-count mismatch closes the scorer's video gate
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=128x72:rate=30",
                    "-frames:v", "9", "-pix_fmt", "yuv420p", str(reference)], check=True)
    assert check.main(["--workspace", str(tmp_path / "sub"), *args]) == 1
    assert json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))["video_gate"]["error"] == "video_mismatch"


@needs_world_tools
def test_derived_defective_submissions_take_their_gate_paths(upstream, tmp_path):
    """derive_submission.py: each defect closes the gate it names, with upstream's own cause."""
    smoke = load_script(PILOT / "smoke_world.py", "_smoke_world")
    derive = load_script(PILOT / "derive_submission.py", "_derive_submission")
    check = load_script(PILOT / "check_submission.py", "_check_submission")
    smoke.main(["--frames", "8", "--width", "128", "--height", "72", "--fps", "30/1", "--out", str(tmp_path / "smoke")])
    reference = tmp_path / "reference.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=128x72:rate=30",
                    "-frames:v", "8", "-pix_fmt", "yuv420p", str(reference)], check=True)
    args = ["--upstream", str(upstream), "--reference", str(reference), "--json", str(tmp_path / "r.json")]
    smoke_files = {p.relative_to(tmp_path / "smoke").as_posix(): p.read_bytes()
                   for p in (tmp_path / "smoke").rglob("*") if p.is_file()}
    for variant, (gate, cause) in derive.EXPECTED.items():
        out = tmp_path / variant
        record = derive.derive(tmp_path / "smoke", variant, out)
        assert "not a reconstruction, not an oracle" in record["label"]
        assert check.main(["--workspace", str(out), "--expect", cause, *args]) == 0, variant
        report = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
        if gate == "video":
            assert report["video_gate"]["error"] == cause and report["world_gate"] is None
        else:
            assert report["video_gate"]["ok"] and report["world_gate"]["error"] == cause
        assert check.main(["--workspace", str(out), *args]) == 1          # not an open submission
        files = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}
        changed = sorted(k for k in files.keys() & smoke_files.keys() if files[k] != smoke_files[k])
        if variant == "nodynamics":
            assert changed == [] and set(smoke_files) - set(files) == {"world/dynamics/cube.npz", "SMOKE_SUBMISSION.json"}
        elif variant == "invalidworld":
            assert changed == ["world/meshes/1.npz"]
    with pytest.raises(SystemExit):
        derive.derive(tmp_path / "smoke", "nodynamics", tmp_path / "nodynamics")   # never overwrites


@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_lib_expected_gate_matches_every_configured_variant():
    """run_case.sh checks each variant against lib.sh's expected_gate; it must agree with
    derive_submission.py's EXPECTED and cover every variant pilot.env.example lists."""
    function = re.search(r"(?ms)^expected_gate\(\) \{.*?^\}$", (PILOT / "lib.sh").read_text(encoding="utf-8")).group(0)
    variants = re.search(r'^VARIANTS="([^"]+)"', (PILOT / "pilot.env.example").read_text(encoding="utf-8"),
                         re.MULTILINE).group(1).split()
    script = function + "\nfor v in " + " ".join(variants) + '; do echo "$v $(expected_gate "$v")"; done\n'
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True, check=True).stdout
    got = dict(line.split() for line in out.splitlines() if line.strip())
    expected = dict(re.findall(r'^    "(\w+)": \("(?:video|world)", "(\w+)"\),$',
                               (PILOT / "derive_submission.py").read_text(encoding="utf-8"), re.MULTILINE))
    assert set(got) == set(variants) and expected
    assert got == {"smoke": "open", "empty": "no_video", **expected}


# -- fetch_case.py ----------------------------------------------------------------------------------

@pytest.fixture
def fetch_case():
    pytest.importorskip("huggingface_hub")
    return load_script(ADAPTER / "scripts" / "fetch_case.py", "_fetch_case")


def test_fetch_case_verifies_non_lfs_files_by_git_blob_hash(fetch_case, tmp_path):
    path = tmp_path / "hello.txt"
    path.write_bytes(b"hello\n")
    assert fetch_case.git_blob_sha1(path) == "ce013625030ba8dba906f756967f9e9ca394464a"   # git hash-object
    fetch_case.verify(path, (6, "git-sha1", "ce013625030ba8dba906f756967f9e9ca394464a"), "hello.txt")
    with pytest.raises(fetch_case.FetchError):
        fetch_case.verify(path, (6, "git-sha1", "0" * 40), "hello.txt")


def test_fetch_case_checks_a_video_against_its_metadata(fetch_case):
    row = {"frames": 84, "width": 1280, "height": 720, "fps": 30.0}
    fetch_case.check_video({"frames": 84, "width": 1280, "height": 720, "r_frame_rate": "30/1"}, row, "real/x")
    with pytest.raises(fetch_case.FetchError):
        fetch_case.check_video({"frames": 83, "width": 1280, "height": 720, "r_frame_rate": "30/1"}, row, "real/x")
    with pytest.raises(fetch_case.FetchError):
        fetch_case.check_video({"frames": 84, "width": 1280, "height": 720, "r_frame_rate": "25/1"}, row, "real/x")


def test_fetch_case_refuses_a_link_only_video_without_rebuild(fetch_case, tmp_path):
    row = {"case": "internet_21_green_plastic_toy", "availability": "script", "frames": 84}

    class Api:   # nothing may be downloaded before the refusal
        def get_paths_info(self, repo, paths, **kwargs):
            raise AssertionError("queried the Hub before refusing")

    with pytest.raises(fetch_case.FetchError, match="--rebuild-videos"):
        fetch_case.fetch_case(Api(), tmp_path, "real", row["case"], None, tmp_path, rebuild_videos=False,
                              metadata={row["case"]: row})
