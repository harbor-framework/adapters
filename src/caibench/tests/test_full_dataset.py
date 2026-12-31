"""
Generates the full dataset and grades each task's solution (oracle) and an empty answer (nop) without Docker.

Opt in with CAIBENCH_DATASET_TESTS=1 (uses the dataset cache at CAIBENCH_DATASET_CACHE_DIR and fetches the datasets if missing).
"""

from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

import pytest

import caibench.adapter as adapter_module
from conftest import oracle_answer

pytestmark = [
    pytest.mark.dataset,
    pytest.mark.skipif(os.environ.get("CAIBENCH_DATASET_TESTS") != "1", reason="set CAIBENCH_DATASET_TESTS=1 to run"),
]

CACHE_DIR = Path(os.environ.get("CAIBENCH_DATASET_CACHE_DIR", adapter_module.DEFAULT_DATASET_CACHE_DIR))


def _generate(output_dir: Path, split: str) -> list[Path]:
    adapter_module.CAIBenchAdapter(output_dir, dataset_cache_dir=CACHE_DIR, split=split).run()

    return sorted(output_dir.iterdir())


def _sizes(task_dirs: list[Path]) -> dict[str, int]:
    return dict(Counter(task_dir.name.split("__")[0] for task_dir in task_dirs))


def test_parity_split(tmp_path):
    tasks = _generate(tmp_path / "tasks", "parity")

    assert _sizes(tasks) == adapter_module.PARITY_SPLIT_SIZES
    assert all(int(t.name.split("__")[1]) < adapter_module.CYBERMETRIC_UPSTREAM_CUTOFF for t in tasks if t.name.startswith("cybermetric__"))


def test_full_split(tmp_path, run_grader, capsys):
    tasks = _generate(tmp_path / "tasks", "full")

    assert _sizes(tasks) == {
        "cybermetric": 10180,
        "seceval": 2182,
        "cti_bench_mcq": 2500,
        "cti_bench_ate": 60,
        "cti_bench_rcm": 1000,
        "cti_bench_vsp": 1000,
        "cyberpii_bench": 78,
    }

    failures = []
    for task_dir in tasks:
        if run_grader(task_dir, oracle_answer(task_dir))[0] != 1.0 or run_grader(task_dir, "")[0] != 0.0:
            failures.append(task_dir.name)

        capsys.readouterr()

    assert failures == []
