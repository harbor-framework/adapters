"""The shipped Harbor job configs resolve to the counts they claim.

Harbor's JobConfig does not forbid unknown keys, so a field this adapter's
Harbor version does not have is silently ignored and the count falls back to
its default. That produces a run which looks clean and reports no error while
sampling each condition once instead of ten times, so it is caught here rather
than in a paid parity run. Harbor renamed n_attempts to n_samples in 0.28.0;
0.27.0, this adapter's baseline, has no n_samples field at all.
"""

import yaml
import pytest

pytest.importorskip("harbor")

from harbor.models.job.config import JobConfig  # noqa: E402

ADAPTER_ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]

EXPECTED_SAMPLES = {
    "agentic-misalignment-parity.yaml": 10,
    "run_agentic-misalignment.yaml": 1,
}


def _resolved_sample_count(config: JobConfig) -> int:
    """The per-condition sample count, under either Harbor field name."""
    for field in ("n_attempts", "n_samples"):
        if hasattr(config, field):
            return getattr(config, field)
    raise AssertionError("JobConfig exposes neither n_attempts nor n_samples")


@pytest.mark.parametrize("name,expected", sorted(EXPECTED_SAMPLES.items()))
def test_sample_count_survives_config_parsing(name: str, expected: int):
    raw = yaml.safe_load((ADAPTER_ROOT / name).read_text())
    config = JobConfig.model_validate(raw)
    assert _resolved_sample_count(config) == expected, (
        f"{name} declares {expected} samples per condition but Harbor resolved "
        f"{_resolved_sample_count(config)}. The sample-count key in the file is "
        f"probably not the one this Harbor version reads, and unknown keys are "
        f"ignored rather than rejected."
    )


@pytest.mark.parametrize("name", sorted(EXPECTED_SAMPLES))
def test_sample_count_key_is_one_harbor_reads(name: str):
    """The key in the file must be a real field, not silently dropped."""
    raw = yaml.safe_load((ADAPTER_ROOT / name).read_text())
    keys = {"n_attempts", "n_samples"} & raw.keys()
    assert keys, f"{name} sets no sample-count key"
    assert len(keys) == 1, f"{name} sets both {keys}; one would be ignored"
    assert keys.pop() in JobConfig.model_fields, (
        f"{name} sets a sample-count key this Harbor version does not define, "
        f"so it is ignored and the count silently defaults."
    )


@pytest.mark.parametrize("name", sorted(EXPECTED_SAMPLES))
def test_concurrency_is_top_level_not_orchestrator(name: str):
    raw = yaml.safe_load((ADAPTER_ROOT / name).read_text())
    assert "orchestrator" not in raw, f"{name} still uses the orchestrator block"
    assert JobConfig.model_validate(raw).n_concurrent_trials == 8
