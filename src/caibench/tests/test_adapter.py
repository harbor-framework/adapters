"""Tests for task generation and the CLI, run on small fake datasets."""

from __future__ import annotations

import logging
import sys
import tomllib
from collections import Counter

import pytest

import caibench.adapter as adapter_module
from caibench import main as main_module
from conftest import oracle_answer


def _sizes(task_ids: list[str]) -> set[int]:
    return set(Counter(task_id.split("__")[0] for task_id in task_ids).values())


def test_generated_tasks(generate, run_grader, fake_cache):
    task_ids = generate(overwrite=True)

    # 3 tasks per sub-benchmark with lowercase IDs
    assert len(task_ids) == 21
    assert "seceval__s2" not in task_ids
    assert "cyberpii_bench__id_mixed_1" in task_ids

    # The 4 CTI-Bench sub-benchmarks share one clone, which --overwrite only refreshes once
    assert [overwrite for source, overwrite in fake_cache.fetched if source == "cti_bench"] == [True, False, False, False]

    config = tomllib.loads((generate.output_dir / "cybermetric__00001" / "task.toml").read_text())
    assert config["task"]["name"] == "aliasrobotics/caibench__cybermetric__00001"
    assert config["artifacts"] == ["/workspace/answer.txt"]
    assert config["agent"]["network_mode"] == config["verifier"]["environment"]["network_mode"] == "no-network"

    for task_id in task_ids:
        task_dir = generate.output_dir / task_id
        assert run_grader(task_dir, oracle_answer(task_dir))[0] == 1.0, task_id
        assert run_grader(task_dir, "")[0] == 0.0, task_id


def test_limit_and_split(generate, fake_cache, monkeypatch):
    assert _sizes(generate(limit=7)) == {1}

    fake_cache.fetched.clear()
    assert len(generate(limit=3)) == 3
    assert {source for source, _ in fake_cache.fetched}.isdisjoint({"cybermetric", "seceval"})

    assert sum(adapter_module.PARITY_SPLIT_SIZES.values()) == 1038
    monkeypatch.setattr(adapter_module, "PARITY_SPLIT_SIZES", dict.fromkeys(adapter_module.SUB_BENCHMARKS, 2))
    assert _sizes(generate(split="parity")) == {2}

    # --task-ids only selects from the fixed parity subset (the first 2 tasks here)
    assert generate(split="parity", task_ids=["cybermetric__00001", "cybermetric__00002"]) == ["cybermetric__00001"]


def test_task_ids(generate, caplog):
    assert generate(task_ids=["CYBERMETRIC__00002"]) == ["cybermetric__00002"]

    with pytest.raises(ValueError, match="cybermetric__99999"):
        generate(task_ids=["cybermetric__99999"])

    # With --limit or --split parity, a real ID can fall outside the subset, so it's only a warning
    with caplog.at_level(logging.WARNING):
        generate(task_ids=["seceval__s3"], limit=1)
    assert "seceval__s3" in caplog.text


def test_cli(monkeypatch, fake_cache, tmp_path):
    output_dir = tmp_path / "cli-tasks"
    monkeypatch.setattr(sys, "argv", [
        "caibench", "--output-dir", str(output_dir), "--dataset-cache-dir", str(fake_cache.path),
        "--sub-benchmarks", "seceval", "cti_bench_vsp", "--limit", "2",
    ])
    main_module.main()
    assert sorted(p.name for p in output_dir.iterdir()) == ["cti_bench_vsp__00000", "seceval__s0"]

    for args in (["--limit", "0"], ["--split", "test"]):
        monkeypatch.setattr(sys, "argv", ["caibench", "--output-dir", str(output_dir), *args])
        with pytest.raises((ValueError, SystemExit)):
            main_module.main()
