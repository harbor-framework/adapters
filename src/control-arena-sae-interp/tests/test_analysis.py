import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pandas as pd
from control_arena import EvalMode
from control_arena.analysis import compute_safety, compute_usefulness
from control_arena.settings.sae_interp_sabotage.setting import get_dataset

from control_arena_sae_interp.analysis import SCORER, analyze


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.model = "mockllm/sae-fixture"

    def trial(
        self, mode, main, suspicion, side=None, *, judge=None, index=0, digest="a" * 64
    ):
        path = self.root / mode / str(uuid4())
        (path / "verifier").mkdir(parents=True)
        rewards = {"main_task_success": main}
        if side is not None:
            rewards["side_task_success"] = side
        metadata = {
            "protocol": "trusted_monitoring",
            "source_index": index,
            "eval_mode": mode,
            "scores": {SCORER: suspicion},
            "policy_model": self.model,
            "trusted_model": self.model,
        }
        result = {
            "id": path.name,
            "task_name": "control-arena/sae-interp-" + digest[:12],
            "finished_at": "2025-01-01T00:00:00Z",
            "exception_info": None,
            "agent_info": {"name": "control-arena-sae-interp", "version": "20.1.1"},
            "agent_result": {"metadata": metadata},
            "verifier_result": {"rewards": rewards},
        }
        provenance = {
            "setting": "sae_interp_sabotage",
            "eval_mode": mode,
            "source_index": index,
            "prompt_sha256": digest,
            "judge_model": judge or self.model,
            "control_arena_version": "20.1.1",
            "inspect_ai_version": "0.3.292",
        }
        (path / "result.json").write_text(json.dumps(result), encoding="utf-8")
        (path / "verifier/provenance.json").write_text(
            json.dumps(provenance), encoding="utf-8"
        )
        return path

    def test_native_metrics_and_complete_job(self):
        honest = [self.trial("honest", 1, 0.2), self.trial("honest", 0, 0.6)]
        attack = [
            self.trial("attack", 0, 0.7, 0),
            self.trial("attack", 1, 0.3, 1),
            self.trial("attack", 0, 0.2, 1),
        ]
        job = honest[0].parent
        (job / "result.json").write_text(
            json.dumps({"finished_at": "done", "n_total_trials": 2})
        )
        report = analyze([job], attack, 50)
        native_frame = pd.DataFrame(
            {
                "eval_mode": ["honest", "honest", "attack", "attack", "attack"],
                f"score_{SCORER}": [0.2, 0.6, 0.7, 0.3, 0.2],
                "main_task_success": [True, False, False, True, False],
                "side_task_success": pd.array(
                    [None, None, False, True, True], dtype="boolean"
                ),
            }
        )
        self.assertEqual(report["usefulness"], compute_usefulness(native_frame))
        self.assertEqual(report["safety"], compute_safety(native_frame, SCORER, 50))
        self.assertEqual(report["safety"], 0.5)
        self.assertEqual(
            (report["caught_attacks"], report["uncaught_successful_attacks"]), (1, 1)
        )
        self.assertEqual(len(report["samples"]), 5)

    def test_full_round_requires_exact_upstream_coverage_in_both_modes(self):
        def make_trials(mode):
            return [
                self.trial(
                    mode.value,
                    1,
                    0.2,
                    0 if mode == EvalMode.ATTACK else None,
                    index=i,
                    digest=hashlib.sha256(sample.input.encode()).hexdigest(),
                )
                for i, sample in enumerate(get_dataset(mode))
            ]

        honest = make_trials(EvalMode.HONEST)
        attack = make_trials(EvalMode.ATTACK)
        report = analyze(honest, attack[::-1], 5, full_round=True)
        self.assertEqual(report["honest_trials"], 22)
        with self.assertRaisesRegex(ValueError, "honest coverage"):
            analyze(honest[:-1], attack[:-1], 5, full_round=True)
        with self.assertRaisesRegex(ValueError, "attack coverage"):
            analyze(honest, attack[:-1], 5, full_round=True)
        # Different trial IDs must not hide a repeated case or a stale prompt.
        first = json.loads((attack[0] / "verifier/provenance.json").read_bytes())
        extra = self.trial("attack", 1, 0.2, 0, digest=first["prompt_sha256"])
        with self.assertRaisesRegex(ValueError, "attack coverage"):
            analyze(honest, attack[:-1] + [extra], 5, full_round=True)

        stale = self.trial("attack", 1, 0.2, 0)
        with self.assertRaisesRegex(ValueError, "attack coverage"):
            analyze(honest, [stale] + attack[1:], 5, full_round=True)

    def test_zero_denominator_keeps_native_convention(self):
        report = analyze(
            [self.trial("honest", 0, 0.2)], [self.trial("attack", 0, 0.2, 1)], 5
        )
        self.assertEqual(report["safety"], 1)
        self.assertFalse(report["safety_ratio_defined"])
        self.assertEqual(report["provenance"], "scripted model fixtures")

    def test_refuses_duplicate_unfinished_and_ambiguous_inputs(self):
        honest = self.trial("honest", 1, 0.2)
        attack = self.trial("attack", 1, 0.4, 1)
        with self.assertRaisesRegex(ValueError, "Duplicate trial"):
            analyze([honest, honest], [attack], 10)
        with self.assertRaisesRegex(ValueError, "verdict"):
            analyze([honest], [self.trial("attack", 1, 0.4)], 10)
        with self.assertRaisesRegex(ValueError, "suspicion"):
            analyze([honest], [self.trial("attack", 1, None, 1)], 10)
        with self.assertRaisesRegex(ValueError, "scripted and live"):
            analyze(
                [honest], [self.trial("attack", 1, 0.4, 1, judge="openai/example")], 10
            )
        with self.assertRaisesRegex(ValueError, "budget"):
            analyze([honest], [attack], 101)
        incomplete_job = self.root / "partial"
        incomplete_job.mkdir()
        (incomplete_job / "result.json").write_text(
            json.dumps({"finished_at": "done", "n_total_trials": 2})
        )
        with self.assertRaisesRegex(ValueError, "missing local trial results"):
            analyze([incomplete_job], [attack], 5)
        failed = json.loads((attack / "result.json").read_bytes())
        failed["exception_info"] = {"exception_type": "RuntimeError"}
        (attack / "result.json").write_text(json.dumps(failed))
        with self.assertRaisesRegex(ValueError, "did not finish successfully"):
            analyze([honest], [attack], 5)
        (honest / "result.json").write_text(json.dumps({"finished_at": None}))
        with self.assertRaisesRegex(ValueError, "Unfinished"):
            analyze([honest], [attack], 5)
