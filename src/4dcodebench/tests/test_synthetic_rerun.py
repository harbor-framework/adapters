"""The synthetic rerun tooling (scripts/real_pilot/run_synthetic.sh, summarize_synthetic.py), on the CPU."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from harbor_4dcodebench.rewards import REWARD_KEYS

ADAPTER = Path(__file__).resolve().parents[1]
PILOT = ADAPTER / "scripts" / "real_pilot"
BASH = shutil.which("bash")
LIQUID = ("B_09", "B_11", "B_13", "B_14", "B_19", "B_28")


@pytest.fixture(scope="module")
def summarize():
    spec = importlib.util.spec_from_file_location("_summarize_synthetic", PILOT / "summarize_synthetic.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def make_world(root: Path, liquid: bool) -> Path:
    (root / "meshes").mkdir(parents=True)
    (root / "meshes" / "1.npz").write_bytes(b"mesh")
    (root / "camera.json").write_text("{}", encoding="utf-8")
    (root / "render.mp4").write_bytes(b"video")
    if liquid:
        (root / "solver").mkdir()
        (root / "solver" / "manifest.json").write_text("{}", encoding="utf-8")
    else:
        (root / "dynamics").mkdir()
        (root / "dynamics" / "1.npz").write_bytes(b"track")
    return root


# -- world ---------------------------------------------------------------------------

def test_world_identical_and_liquid_restoration(summarize, tmp_path):
    reference = make_world(tmp_path / "ref", liquid=False)
    submitted = tmp_path / "sub"
    shutil.copytree(reference, submitted)
    result = summarize.compare_worlds(reference, submitted)
    assert result["identical"] and not result["restored_empty_dynamics"]

    liquid = make_world(tmp_path / "liquid-ref", liquid=True)
    delivered = tmp_path / "liquid-sub"
    shutil.copytree(liquid, delivered)
    (delivered / "dynamics").mkdir()
    result = summarize.compare_worlds(liquid, delivered)
    assert result["identical"] and result["restored_empty_dynamics"]


def test_world_rejects_every_other_difference(summarize, tmp_path):
    liquid = make_world(tmp_path / "ref", liquid=True)
    cases = {
        "a non-empty dynamics/": lambda w: ((w / "dynamics").mkdir(), (w / "dynamics" / "x.npz").write_bytes(b"x")),
        "a changed byte": lambda w: (w / "meshes" / "1.npz").write_bytes(b"mesk"),
        "a missing file": lambda w: (w / "camera.json").unlink(),
        "an extra file": lambda w: (w / "extra.txt").write_text("x", encoding="utf-8"),
    }
    for index, (label, change) in enumerate(cases.items()):
        submitted = tmp_path / f"sub{index}"
        shutil.copytree(liquid, submitted)
        change(submitted)
        assert summarize.compare_worlds(liquid, submitted)["problems"], label

    # an empty dynamics/ beside a non-liquid world that has none is not a restoration
    plain = tmp_path / "plain"
    make_world(plain, liquid=False)
    shutil.rmtree(plain / "dynamics")
    submitted = tmp_path / "plain-sub"
    shutil.copytree(plain, submitted)
    (submitted / "dynamics").mkdir()
    assert summarize.compare_worlds(plain, submitted)["problems"]


# -- memory and OOM --------------------------------------------------------------------

def test_peak_memory_and_oom_parsing(summarize, tmp_path):
    tsv = tmp_path / "memory.tsv"
    tsv.write_text("1\tscorer\t512MiB / 64GiB\n2\tscorer\t41.5GiB / 64GiB\n3\tagent\t1.2GiB / 251.5GiB\n"
                   "4\tbroken line\n5\tscorer\t0B / 0B\n", encoding="utf-8")
    peak = summarize.peak_memory(tsv)
    assert peak["container"] == "scorer" and peak["used_gib"] == 41.5 and peak["limit_gib"] == 64.0
    assert summarize.peak_memory(tmp_path / "none.tsv") is None

    oom = tmp_path / "oom.txt"
    oom.write_text("before 3\nafter 4\n", encoding="utf-8")
    assert summarize.oom_kills(oom) == 1
    oom.write_text("before unknown\nafter unknown\n", encoding="utf-8")
    assert summarize.oom_kills(oom) is None


# -- summary ---------------------------------------------------------------------------

def scorer_output(results: Path, value: float = 1.0, errors: tuple[str, ...] = ()) -> None:
    results.mkdir(parents=True)
    reward = {key: value for key in REWARD_KEYS}
    for key in ("uni3d_moge_scene", "flow_distribution", "track2d_dtw", "depth_error"):
        reward[key] = "not_applicable"
    for key in errors:
        reward[key] = "error"
    detail = {"status": "ok", "video_gate": {"ok": True}, "world_gate": {"ok": True}, "gate_failure": None}
    (results / "reward.json").write_text(json.dumps(reward), encoding="utf-8")
    (results / "reward.detail.json").write_text(json.dumps(detail), encoding="utf-8")


def fake_case(out: Path, home: Path, case: str, liquid: bool, *, restored: bool | None = None,
              errors: tuple[str, ...] = (), oom_after: int = 0, compare_problems: tuple[str, ...] = ()) -> None:
    make_world(home / "data" / "synthetic" / case / "world", liquid=liquid)
    C = out / "cases" / case
    C.mkdir(parents=True)
    for stage in ("fetch", "integrity", "task", "world", "compare"):
        (C / f"{stage}.ok").write_text("ok\n", encoding="utf-8")
    (C / "original.ok").write_text("original-a1\n", encoding="utf-8")
    (C / "harbor.ok").write_text("harbor-a1\n", encoding="utf-8")
    scorer_output(C / "original-a1" / "results", errors=errors)
    (C / "harbor-a1").mkdir()
    (C / "harbor-a1" / "trial").write_text(f"{case}-a1\n", encoding="utf-8")
    for side, directory in (("original", C / "original-a1"), ("harbor", C / "harbor-a1")):
        (directory / f"timing-{side}.json").write_text('{"exit": 0, "runtime_sec": 60}', encoding="utf-8")
        (directory / f"memory-{side}.tsv").write_text("1\tscorer\t20GiB / 64GiB\n", encoding="utf-8")
        (directory / f"oom-{side}.txt").write_text(f"before 0\nafter {oom_after}\n", encoding="utf-8")
    trial = out / "trials" / f"{case}-a1"
    scorer_output(trial / "verifier" / "4dcodebench" / "results", errors=errors)
    rewards = {"executable": 1}
    (trial / "verifier" / "reward.json").write_text(json.dumps(rewards), encoding="utf-8")
    readings = {"reference_empty_dynamics_restored": liquid if restored is None else restored}
    (trial / "verifier" / "4dcodebench_readings.json").write_text(json.dumps(readings), encoding="utf-8")
    (trial / "result.json").write_text("{}", encoding="utf-8")
    world = {"identical": True, "restored_empty_dynamics": liquid, "files": 4, "bytes": 10, "problems": []}
    (C / "world.json").write_text(json.dumps(world), encoding="utf-8")
    (C / "compare.json").write_text(json.dumps({"rows": [], "problems": list(compare_problems)}), encoding="utf-8")
    (C / "compare.exit").write_text("1\n" if compare_problems else "0\n", encoding="utf-8")


def test_summary_passes_good_cases_and_writes_reports(summarize, tmp_path):
    out, home = tmp_path / "out", tmp_path / "home"
    fake_case(out, home, "B_09", liquid=True)
    fake_case(out, home, "G_02", liquid=False)
    fake_case(out, home, "B_01", liquid=False)
    assert summarize.main(["summary", "--out", str(out), "--data-home", str(home),
                           "--cases", "B_09 G_02 B_01", "--memory-mb", "65536"]) == 0
    report = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert [(r["case"], r["group"], r["passed"]) for r in report["cases"]] == [
        ("B_09", "liquid-only", True), ("G_02", "memory", True), ("B_01", "control", True)]
    assert report["cases"][1]["original_peak_memory"]["used_gib"] == 20.0
    assert "overall: PASSED" in (out / "summary.md").read_text(encoding="utf-8")
    assert (out / "results.csv").read_text(encoding="utf-8").count("\n") == 1 + 3 * len(REWARD_KEYS)


@pytest.mark.parametrize("change, expected", [
    ({"errors": ("interpenetration",)}, "error on interpenetration"),
    ({"restored": False}, "restored the reference dynamics/"),
    ({"oom_after": 1}, "OOM kill"),
    ({"compare_problems": ("scene_3d: |1 - 0.9| = 0.1 > 0",)}, "comparison"),
])
def test_summary_fails_a_missed_expectation(summarize, tmp_path, change, expected):
    out, home = tmp_path / "out", tmp_path / "home"
    fake_case(out, home, "B_11", liquid=True, **change)
    assert summarize.main(["summary", "--out", str(out), "--data-home", str(home), "--cases", "B_11"]) == 1
    [row] = json.loads((out / "summary.json").read_text(encoding="utf-8"))["cases"]
    assert not row["passed"] and any(expected in p for p in row["problems"]), row["problems"]


def test_g02_interpenetration_oom_is_a_known_exception(summarize, tmp_path):
    out, home = tmp_path / "out", tmp_path / "home"
    fake_case(out, home, "G_02", liquid=False, errors=("interpenetration",), oom_after=1)
    assert summarize.main(["summary", "--out", str(out), "--data-home", str(home), "--cases", "G_02"]) == 0
    [row] = json.loads((out / "summary.json").read_text(encoding="utf-8"))["cases"]
    assert row["passed"] and not row["problems"] and len(row["known_exception"]) == 3, row
    text = (out / "summary.md").read_text(encoding="utf-8")
    assert "overall: PASSED** (1/1 cases; 1 with a documented known exception)" in text
    assert "yes (known exception)" in text


@pytest.mark.parametrize("change, expected", [
    ({"errors": ("interpenetration", "scene_3d")}, "error on scene_3d"),   # another key
    ({"one_side": True}, "known-exception keys differ"),                   # only one side
])
def test_g02_exception_covers_nothing_else(summarize, tmp_path, change, expected):
    out, home = tmp_path / "out", tmp_path / "home"
    fake_case(out, home, "G_02", liquid=False, errors=change.get("errors", ("interpenetration",)), oom_after=1)
    if change.get("one_side"):
        results = out / "trials" / "G_02-a1" / "verifier" / "4dcodebench" / "results" / "reward.json"
        results.write_text(json.dumps(json.loads(results.read_text(encoding="utf-8")) | {"interpenetration": 0.9}),
                           encoding="utf-8")
    assert summarize.main(["summary", "--out", str(out), "--data-home", str(home), "--cases", "G_02"]) == 1
    [row] = json.loads((out / "summary.json").read_text(encoding="utf-8"))["cases"]
    assert not row["passed"] and any(expected in p for p in row["problems"]), row["problems"]


def test_summary_never_passes_an_unfinished_case(summarize, tmp_path):
    out, home = tmp_path / "out", tmp_path / "home"
    fake_case(out, home, "S_02", liquid=False)
    (out / "cases" / "S_02" / "compare.ok").unlink()
    (out / "cases" / "S_02" / "compare.failed").write_text("boom", encoding="utf-8")
    assert summarize.main(["summary", "--out", str(out), "--data-home", str(home), "--cases", "S_02"]) == 1
    [row] = json.loads((out / "summary.json").read_text(encoding="utf-8"))["cases"]
    assert any("stage compare not done (failed: boom)" in p for p in row["problems"])


def test_control_case_must_stay_at_one(summarize, tmp_path):
    out, home = tmp_path / "out", tmp_path / "home"
    fake_case(out, home, "B_01", liquid=False)
    results = out / "trials" / "B_01-a1" / "verifier" / "4dcodebench" / "results" / "reward.json"
    reward = json.loads(results.read_text(encoding="utf-8")) | {"scene_3d": 0.99}
    results.write_text(json.dumps(reward), encoding="utf-8")
    assert summarize.main(["summary", "--out", str(out), "--data-home", str(home), "--cases", "B_01"]) == 1


# -- run_synthetic.sh and its configuration ------------------------------------------------

def test_configuration_lists_the_eight_rerun_cases_and_the_control():
    example = re.search(r'^SYNTHETIC_CASES="([^"]+)"', (PILOT / "pilot.env.example").read_text(encoding="utf-8"),
                        re.MULTILINE).group(1).split()
    default = re.search(r'SYNTHETIC_CASES="\$\{SYNTHETIC_CASES:-([^}]+)\}"',
                        (PILOT / "lib.sh").read_text(encoding="utf-8")).group(1).split()
    assert example == default
    assert set(example) == {*LIQUID, "G_02", "S_02", "B_01"}


def test_run_synthetic_stages_match_the_summary(summarize):
    script = (PILOT / "run_synthetic.sh").read_text(encoding="utf-8")
    stages = re.findall(r'stage_done "\$C" (\w+)', script)
    assert tuple(stages) == summarize.STAGES


def test_vm_setup_runs_each_step_with_set_e():
    """As an `if` condition or left of `||`, a step would run with set -e ignored (the
    2026-12-09 host had no ffmpeg, and the tools step still reported ok)."""
    script = (PILOT / "vm_setup.sh").read_text(encoding="utf-8")
    assert re.search(r'^\s*\( set -e; "step_\$step" \) > "\$S/\$step\.log" 2>&1\n\s*rc=\$\?$', script, re.MULTILINE)
    assert not re.search(r'(if|\|\||&&)\s*\(?\s*(set -e;\s*)?"step_\$step"', script)
    assert "--with click" in script


@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_run_synthetic_parses():
    script = (PILOT / "run_synthetic.sh").as_posix()
    if re.match(r"^[A-Za-z]:/", script):
        script = "/" + script[0].lower() + script[2:]
    subprocess.run([BASH, "-n", script], check=True)
