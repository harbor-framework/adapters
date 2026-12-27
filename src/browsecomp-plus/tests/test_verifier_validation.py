"""The validation harness must not accept grader failures as negative evidence."""

import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("harbor")
SCRIPT = Path(__file__).resolve().parents[1] / "scripts/validate_separate_verifier.py"
SPEC = importlib.util.spec_from_file_location("verifier_validation", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Validation helper could not be loaded")
helper = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(helper)


@pytest.mark.parametrize(
    ("correct", "logs", "accepted"),
    [
        (False, "Judge Output: parsed verdict=no\n", True),
        (None, "Judge Output: parsed verdict=no\n", False),
        (False, "Judge Result: correct=false\n", False),
        (False, "Judge Output:\ncorrect: no\n", False),
        (False, "Judge Output: parsed verdict=yes\n", False),
        (
            False,
            "Judge Output: parsed verdict=no\nJudge Output: parsed verdict=no\n",
            False,
        ),
    ],
)
def test_negative_control_requires_parsed_live_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, correct, logs: str, accepted: bool
) -> None:
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    (artifacts / "prediction.txt").write_text(helper.WRONG_ANSWER)
    verifier = tmp_path / "verifier"
    verifier.mkdir()
    (verifier / "metrics.json").write_text(json.dumps({"correct": correct}))
    test_stdout_path = verifier / "test-stdout.txt"
    test_stdout_path.write_text(logs)
    result_path = tmp_path / "result.json"
    result_path.write_text("{}")
    paths = SimpleNamespace(
        artifacts_dir=artifacts,
        verifier_dir=verifier,
        test_stdout_path=test_stdout_path,
        result_path=result_path,
        trial_dir=tmp_path,
    )

    class FakeTrial:
        @staticmethod
        async def create(_config):
            return FakeTrial()

        def __init__(self):
            self.paths = paths

        def add_hook(self, *_args):
            return None

        async def run(self):
            return SimpleNamespace(
                exception_info=None,
                verifier_environment_mode="separate",
                verifier_result=SimpleNamespace(rewards={"reward": 0.0}),
                reward_valid=True,
                id="synthetic-trial",
                trial_name="synthetic-negative",
            )

    monkeypatch.setattr(helper, "Trial", FakeTrial)
    action = helper.run_control(tmp_path / "1", tmp_path, "wrong")
    if accepted:
        evidence = asyncio.run(action)
        assert evidence["reward"] == 0.0
        assert evidence["live_judge_used"] is True
    else:
        with pytest.raises(RuntimeError):
            asyncio.run(action)
