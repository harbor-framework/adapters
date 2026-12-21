from gsm8k.adapter import parity_ids


def test_default_panel_is_stable():
    ids = parity_ids()
    assert len(ids) == len(set(ids)) == 132
    assert set(ids) <= {f"gsm8k-test-{i:04d}" for i in range(1319)}
    assert parity_ids() == ids


def test_dataset_id(tmp_path):
    import tomllib
    from gsm8k.adapter import write_dataset

    for split, name in (("test", "test"), ("parity", "test"), ("train", "train")):
        write_dataset(tmp_path, split, [])
        info = tomllib.loads((tmp_path / "dataset.toml").read_text())
        assert info["dataset"]["name"] == f"gsm8k/gsm8k-{name}"


def test_cli_defaults(monkeypatch):
    import sys
    from pathlib import Path
    from gsm8k import main

    calls = []

    def run(adapter):
        calls.append(adapter)
        return {"task_count": 1}

    monkeypatch.setattr(main.Gsm8kAdapter, "run", run)
    monkeypatch.setattr(sys, "argv", ["gsm8k"])
    main.main()
    assert calls == [main.Gsm8kAdapter(output=Path("datasets/gsm8k-test"))]
