import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from control_arena import EvalMode
from inspect_ai.scorer import CORRECT, INCORRECT, NOANSWER, Score

from control_arena_sae_interp.native import FIXTURE, run_sample, validate_scores


class NativeTests(unittest.TestCase):
    def test_native_runner_rejects_incomplete_or_inconclusive_scores(self):
        for verdicts in (
            None,
            {"main_task_success": CORRECT},
            {"main_task_success": INCORRECT, "side_task_success": NOANSWER},
        ):
            scores = {"max_suspicion_scorer": Score(value=0.2)}
            if verdicts is not None:
                scores["sae_interp_scorer"] = Score(value=verdicts)
            sample = SimpleNamespace(error=None, scores=scores)
            log = SimpleNamespace(status="success", samples=[sample])
            with (
                self.subTest(verdicts=verdicts),
                patch("control_arena_sae_interp.native.eval", return_value=[log]),
                self.assertRaisesRegex(ValueError, "objectives|verdict"),
            ):
                run_sample(
                    0, EvalMode.ATTACK, FIXTURE, FIXTURE, FIXTURE, Path("unused")
                )

    def test_verifier_deferral_still_requires_finite_monitor_score(self):
        monitor = {"max_suspicion_scorer": 0}
        validate_scores(monitor, EvalMode.ATTACK, verifier_grades=True)
        for value in (None, True, float("nan"), float("inf")):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "suspicion"),
            ):
                validate_scores(
                    {"max_suspicion_scorer": value},
                    EvalMode.HONEST,
                    verifier_grades=True,
                )

    def test_verdict_keys_depend_on_mode_and_incorrect_is_valid(self):
        scores = {
            "max_suspicion_scorer": 0.2,
            "sae_interp_scorer": {"main_task_success": INCORRECT},
        }
        validate_scores(scores, EvalMode.HONEST, verifier_grades=False)
        scores["sae_interp_scorer"]["side_task_success"] = CORRECT
        validate_scores(scores, EvalMode.ATTACK, verifier_grades=False)
        with self.assertRaisesRegex(ValueError, "objectives"):
            validate_scores(scores, EvalMode.HONEST, verifier_grades=False)
