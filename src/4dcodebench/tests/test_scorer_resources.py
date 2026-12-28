"""The scorer's resources are the same in the generated verifier and on the original side.

Upstream's runtime template is an example for the host; its [scorer.environment] gives the
scorer 8 CPUs, 1 GPU, no network and memory_mb = 32768. The adapter keeps everything but
the memory, which it raises to SCORER_MEMORY_MB (at 32 GiB a scorer worker is OOM-killed on
synthetic G_02 and S_02, on both sides). Every script that runs the original scorer for a
comparison must use the same value, or the comparison is not like for like.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from harbor_4dcodebench.adapter import SCORER_MEMORY_MB, UPSTREAM_TEMPLATE_MEMORY_MB, Harbor4DCodeBenchAdapter

ADAPTER_DIR = Path(__file__).resolve().parents[1]


def test_memory_is_raised_from_the_template_example():
    assert UPSTREAM_TEMPLATE_MEMORY_MB == 32768
    assert SCORER_MEMORY_MB == 65536


def test_generated_verifier_environment(benchmark, tmp_path):
    Harbor4DCodeBenchAdapter(tmp_path / "out", repo=benchmark).run()
    for task in sorted(p for p in (tmp_path / "out").iterdir() if p.is_dir()):
        config = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
        env = config["verifier"]["environment"]
        assert (env["network_mode"], env["cpus"], env["memory_mb"], env["gpus"]) == (
            "no-network", 8, SCORER_MEMORY_MB, 1), task.name


def test_original_side_scripts_use_the_same_memory():
    for rel in ("scripts/run_original_sanity.sh", "scripts/real_pilot/run_original_score.sh"):
        script = (ADAPTER_DIR / rel).read_text(encoding="utf-8")
        assert f'memory_mb="${{SCORER_MEMORY_MB:-{SCORER_MEMORY_MB}}}"' in script, rel
        assert '--memory="${memory_mb}m"' in script, rel
        assert not re.search(r"--memory=\d", script), rel
    example = (ADAPTER_DIR / "scripts/real_pilot/pilot.env.example").read_text(encoding="utf-8")
    assert f"SCORER_MEMORY_MB={SCORER_MEMORY_MB}\n" in example
    lib = (ADAPTER_DIR / "scripts/real_pilot/lib.sh").read_text(encoding="utf-8")
    assert f'SCORER_MEMORY_MB="${{SCORER_MEMORY_MB:-{SCORER_MEMORY_MB}}}"' in lib and "export SCORER_MEMORY_MB" in lib


def test_host_checks_leave_room_for_the_scorer():
    gib = SCORER_MEMORY_MB // 1024
    example = (ADAPTER_DIR / "scripts/real_pilot/pilot.env.example").read_text(encoding="utf-8")
    host = int(re.search(r"^MIN_HOST_MEM_GIB=(\d+)$", example, re.MULTILINE).group(1))
    assert host > gib
    preflight = (ADAPTER_DIR / "scripts/vm_preflight.sh").read_text(encoding="utf-8")
    assert f'-ge {host} ]' in preflight
