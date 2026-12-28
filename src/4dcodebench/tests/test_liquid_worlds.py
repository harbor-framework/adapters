"""Synthetic worlds that hold only an identity-less liquid: `solver/` and an EMPTY `dynamics/`.

Upstream's world format requires `dynamics/` beside a liquid's `solver/` (the liquid's
tracks come from the solver bake), so such a world's `dynamics/` is empty. The published
packed world cannot carry an empty directory and the upstream `scripts/download_data.py`
`unpack` does not create one, so the reference world arrives without it (B_09, B_11,
B_13, B_14, B_19, B_28), and upstream's own gate then rejects it.

The adapter generates the task with the world as published (git and the dataset hubs
keep no empty directory either) and restores the empty directory at run time: in the
delivered oracle world (`solution/solve.sh`) and in the verifier's reference world
(`tests/run_verifier.py`). Only that empty directory is added. A delivered world is
never repaired: an agent that leaves out `dynamics/` is scored as delivered.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import add_case, write
from harbor_4dcodebench.adapter import (
    REQUIRED_DATA,
    AdapterError,
    Harbor4DCodeBenchAdapter,
    liquid_only_world,
    required_data,
)
from test_verifier import deliver, make_verifier, read

ADAPTER_DIR = Path(__file__).resolve().parents[1]


def liquid_case(repo: Path, name: str = "LQ_01") -> Path:
    add_case(repo, "synthetic", name)
    world = repo / "data" / "synthetic" / name / "world"
    shutil.rmtree(world / "dynamics")
    write(world / "solver" / "manifest.json", "{}")
    return world


def tree(root: Path) -> dict[str, bytes | None]:
    """Every file (bytes) and directory (None) under `root`, by relative path."""
    return {p.relative_to(root).as_posix(): (p.read_bytes() if p.is_file() else None)
            for p in sorted(root.rglob("*"))}


def test_a_liquid_only_world_is_generated_as_published(fake_repo, tmp_path):
    world = liquid_case(fake_repo)
    assert liquid_only_world(world)
    assert required_data("synthetic", world.parent) == tuple(
        name for name in REQUIRED_DATA["synthetic"] if name != "world/dynamics")

    written = Harbor4DCodeBenchAdapter(tmp_path / "out", repo=fake_repo).run()
    task = tmp_path / "out" / "synthetic-lq-01"
    assert written == [task]
    case = json.loads((task / "tests" / "case.json").read_text(encoding="utf-8"))
    assert "world/dynamics" not in case["required_data"]
    for copy in (task / "tests" / "bench" / "data" / "synthetic" / "LQ_01" / "world", task / "solution" / "world"):
        assert (copy / "solver" / "manifest.json").is_file()
        assert not (copy / "dynamics").exists()      # as published; restored at run time


def test_dynamics_is_still_required_without_a_solver(fake_repo, tmp_path):
    add_case(fake_repo, "synthetic", "B_02")
    shutil.rmtree(fake_repo / "data" / "synthetic" / "B_02" / "world" / "dynamics")
    assert not liquid_only_world(fake_repo / "data" / "synthetic" / "B_02" / "world")
    assert required_data("synthetic", fake_repo / "data" / "synthetic" / "B_02") == REQUIRED_DATA["synthetic"]
    with pytest.raises(AdapterError, match=r"synthetic/B_02: \['world/dynamics'\]"):
        Harbor4DCodeBenchAdapter(tmp_path / "out", repo=fake_repo).run()
    # the real split never requires a world
    assert required_data("real", fake_repo / "data" / "real" / "x") == REQUIRED_DATA["real"]


def oracle_delivery(root: Path, solution: Path) -> None:
    """What the oracle's solve.sh leaves in /workspace for a liquid-only world."""
    deliver(root, solution)
    (root / "workspace" / "world" / "dynamics").mkdir()


def test_the_verifier_restores_only_the_empty_reference_dynamics(fake_repo, tmp_path, monkeypatch):
    liquid_case(fake_repo)
    verifier = make_verifier(fake_repo, "LQ_01", tmp_path, monkeypatch)
    reference = verifier.BENCH / "data" / "synthetic" / "LQ_01" / "world"
    before = tree(reference)
    oracle_delivery(verifier.root, verifier.solution)

    assert verifier.main() == 0
    after = tree(reference)
    assert after == before | {"dynamics": None}          # one empty directory, nothing else
    assert not any((reference / "dynamics").iterdir())
    logs = verifier.root / "logs" / "verifier"
    assert read(logs / "reward.json")["executable"] == 1.0
    readings = read(logs / "4dcodebench_readings.json")
    assert readings["status"] == "ok" and readings["reference_empty_dynamics_restored"] is True

    # a second run finds the directory in place and changes nothing
    assert verifier.main() == 0
    assert tree(reference) == after
    assert read(logs / "4dcodebench_readings.json")["reference_empty_dynamics_restored"] is False


def test_a_delivered_world_without_dynamics_is_scored_as_delivered(fake_repo, tmp_path, monkeypatch):
    """The restoration is for the reference world only: an agent's omission is not repaired."""
    liquid_case(fake_repo)
    verifier = make_verifier(fake_repo, "LQ_01", tmp_path, monkeypatch)
    deliver(verifier.root, verifier.solution)            # solver/, no dynamics/
    delivered = tree(verifier.root / "workspace")

    assert verifier.main() == 0
    assert tree(verifier.root / "workspace") == delivered
    logs = verifier.root / "logs" / "verifier"
    assert read(logs / "reward.json")["executable"] == 0.0
    assert read(logs / "4dcodebench_readings.json")["status"] == "gate_failure"


def test_a_world_with_dynamics_is_left_alone(benchmark, tmp_path, monkeypatch):
    verifier = make_verifier(benchmark, "B_01", tmp_path, monkeypatch)
    reference = verifier.BENCH / "data" / "synthetic" / "B_01" / "world"
    before = tree(reference)
    deliver(verifier.root, verifier.solution)
    assert verifier.main() == 0
    assert tree(reference) == before
    assert read(verifier.root / "logs" / "verifier" / "4dcodebench_readings.json")[
        "reference_empty_dynamics_restored"] is False


def run_solve(task: Path, root: Path) -> subprocess.CompletedProcess:
    """Run the generated solve.sh under bash with /workspace and /solution moved under `root`."""
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("needs bash")
    script = (task / "solution" / "solve.sh").read_text(encoding="utf-8")
    rooted = root.as_posix()
    if re.match(r"^[A-Za-z]:/", rooted):                 # Git Bash on Windows
        rooted = f"/{rooted[0].lower()}{rooted[2:]}"
    script = re.sub(r"(?<=[\s\"'])/(workspace|solution)\b", lambda m: f"{rooted}/{m.group(1)}", script)
    shutil.copytree(task / "solution", root / "solution")
    (root / "workspace").mkdir(parents=True)
    path = root / "solve.sh"
    path.write_text(script, encoding="utf-8", newline="\n")
    return subprocess.run([bash, str(path)], capture_output=True, text=True)


def test_the_oracle_restores_the_empty_dynamics_of_a_liquid_world(fake_repo, tmp_path):
    liquid_case(fake_repo)
    add_case(fake_repo, "synthetic", "B_01")
    Harbor4DCodeBenchAdapter(tmp_path / "out", repo=fake_repo).run()

    result = run_solve(tmp_path / "out" / "synthetic-lq-01", tmp_path / "liquid")
    assert result.returncode == 0, result.stderr
    world = tmp_path / "liquid" / "workspace" / "world"
    published = tree(tmp_path / "out" / "synthetic-lq-01" / "solution" / "world")
    assert tree(world) == published | {"dynamics": None}
    assert "restored the empty dynamics/" in result.stdout

    result = run_solve(tmp_path / "out" / "synthetic-b-01", tmp_path / "regular")
    assert result.returncode == 0, result.stderr
    assert tree(tmp_path / "regular" / "workspace" / "world") == tree(
        tmp_path / "out" / "synthetic-b-01" / "solution" / "world")
    assert "restored" not in result.stdout


def test_the_original_side_applies_the_same_rule():
    """run_original_sanity.sh restores the same empty directory in its data root."""
    script = (ADAPTER_DIR / "scripts" / "run_original_sanity.sh").read_text(encoding="utf-8")
    assert '[ -d "$data/$case/world/solver" ] && [ ! -e "$data/$case/world/dynamics" ]' in script
    assert 'mkdir "$data/$case/world/dynamics"' in script
