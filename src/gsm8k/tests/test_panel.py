from gsm8k.adapter import parity_ids


def test_default_panel_is_stable():
    ids = parity_ids()
    assert len(ids) == len(set(ids)) == 132
    assert set(ids) <= {f"gsm8k-test-{i:04d}" for i in range(1319)}
    assert parity_ids() == ids
