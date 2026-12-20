"""Exercise panel selection without network access or private results."""

from collections import Counter
import json
import sys
import tomllib

import pytest

from mmlu import main


def test_frozen_panel():
    ids = main.PARITY_IDS.read_text().splitlines()
    assert len(ids) == len(set(ids)) == 570
    subjects = Counter(name.rsplit("-", 1)[0] for name in ids)
    assert len(subjects) == 57 and set(subjects.values()) == {10}


def generate(tmp_path, monkeypatch, *args):
    source = tmp_path / "sample_test.csv"
    source.write_text("First,a,b,c,d,A\nSecond,a,b,c,d,B\n")
    ids = tmp_path / "ids"
    ids.write_text("mmlu-test-sample-00002\nmmlu-test-sample-00001\n")
    monkeypatch.setattr(main, "PARITY_IDS", ids)
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["mmlu", "--source", str(tmp_path), "--output-dir", str(out), *args])
    main.main()
    info = tomllib.loads((out / "dataset.toml").read_text())
    assert info["dataset"]["name"] == "mmlu/mmlu-test"
    return [r["task_name"] for r in json.loads((out / "manifest.json").read_text())["tasks"]]


def test_limit_after_panel_selection(tmp_path, monkeypatch):
    assert generate(tmp_path, monkeypatch, "--split", "parity", "--limit", "1") == ["mmlu-test-sample-00001"]


def test_mixed_ids(tmp_path, monkeypatch):
    ids = ["mmlu-test-sample-00001", "mmlu-test-sample-00002"]
    assert generate(tmp_path, monkeypatch, "--task-ids", "mmlu/" + ",".join(ids)) == ids


@pytest.mark.parametrize("args", [("--limit", "0"), ("--task-ids", "mmlu/"), ("--coverage",)])
def test_invalid_panel_options(tmp_path, monkeypatch, args):
    with pytest.raises(SystemExit):
        generate(tmp_path, monkeypatch, "--split", "parity", *args)
