"""Offline regression tests for interrupted and regraded parity runs."""

import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import parity_runner as runner


class ParityRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.out = self.root / "results"
        self.enterContext(patch.object(runner, "OUTPUT_DIR", self.out))
        self.enterContext(
            patch.object(runner, "ensure_upstream", return_value=self.root)
        )
        self.enterContext(patch.object(runner, "check_vendored_rubric"))
        self.enterContext(patch.dict(os.environ, OPENAI_API_KEY="offline"))
        self.enterContext(patch.object(runner, "JUDGE_MODEL", "judge-B"))
        self.grade = self.enterContext(patch.object(runner.judge, "score_paper"))
        (self.root / "tasks").mkdir()
        for name in ("workshop_a", "workshop_b", "pilot"):
            (self.root / "tasks" / f"{name}.md").write_text("topic")
        self.task = self.out / "workshop-a"
        self.enterContext(patch.object(runner, "patch_upstream_model_list"))
        self.discover = self.enterContext(
            patch.object(runner, "coding_agent_available", return_value=None)
        )
        self.generate = self.enterContext(
            patch.object(runner, "run_upstream_task", return_value=None)
        )

    def save_paper(self):
        self.task.mkdir(parents=True)
        (self.task / "topic.md").write_text("topic")
        (self.task / "paper.md").write_text("paper")

    def invoke(self, *args):
        with patch.object(sys, "argv", ["parity_runner.py", *args]):
            runner.main()

    def summary(self):
        return json.loads((self.out / "parity_rewards.json").read_text())

    def old_grade(self):
        self.save_paper()
        grade = {"judge": "judge-A", "protocol": runner.JUDGE_PROTOCOL, "reward": 0.75}
        (self.task / "reward.json").write_text(json.dumps(grade))
        (self.task / "review.json").write_text("old review")
        return grade

    def test_switch_judge_then_resume(self):
        old = self.old_grade()
        review = {aspect: {"score": 7} for aspect in runner.judge.ASPECTS}
        review["Confidence"] = 4
        self.grade.return_value = (0.6667, review)
        self.invoke("--judge-only", "--task-ids", "workshop_a")
        self.grade.assert_called_once_with("topic", "paper", "judge-B")
        self.assertEqual(self.summary()["judge"], "judge-B")
        self.assertEqual(self.summary()["mean"], 0.6667)
        (attempt,) = (self.task / "attempts").iterdir()
        self.assertEqual(json.loads((attempt / "reward.json").read_text()), old)
        self.assertEqual((attempt / "review.json").read_text(), "old review")
        self.invoke("--judge-only")
        self.grade.assert_called_once()
        self.assertEqual(self.summary()["mean"], 0.6667)

    def test_legacy_papers_can_only_be_regraded(self):
        self.save_paper()
        manifest = self.out / "manifest.json"
        with self.assertRaisesRegex(SystemExit, "no generation manifest"):
            self.invoke("--task-ids", "workshop_a", "--model", "new")
        self.assertFalse(manifest.exists())
        self.grade.return_value = (0.5, None)
        self.invoke("--judge-only", "--task-ids", "workshop_a")
        self.assertNotIn("generation", json.loads(manifest.read_text()))
        with self.assertRaisesRegex(SystemExit, "Generation settings"):
            self.invoke("--model", "new")
        self.generate.assert_not_called()
        self.assertEqual((self.task / "paper.md").read_text(), "paper")

    def test_rejects_legacy_upstream_intermediates(self):
        stage = self.root / "end2end_parity_one" / "workshop_a"
        stage.mkdir(parents=True)
        (stage / "proposal.md").write_text("prior proposal")
        with self.assertRaisesRegex(SystemExit, "no generation manifest"):
            self.invoke("--model", "one", "--task-ids", "workshop_a")
        self.assertFalse((self.out / "manifest.json").exists())
        self.generate.assert_not_called()

    def test_resume_rejects_a_different_generation_model(self):
        self.invoke("--skip-judge", "--task-ids", "workshop_a", "--model", "one")
        with self.assertRaisesRegex(SystemExit, "Generation settings"):
            self.invoke("--skip-judge", "--model", "two")
        self.grade.assert_not_called()

    def test_resume_rejects_newly_available_cli(self):
        self.invoke("--skip-judge", "--task-ids", "workshop_a")
        self.discover.return_value = "codex"
        with self.assertRaisesRegex(SystemExit, "Generation settings"):
            self.invoke("--skip-judge")
        self.generate.assert_called_once()
        self.assertIsNone(self.generate.call_args.args[2])

    def test_resume_checks_actual_cli_and_uses_it_once(self):
        self.discover.side_effect = ["codex", "codex", "claude"]
        self.invoke("--skip-judge", "--task-ids", "workshop_a")
        self.invoke("--skip-judge")
        with self.assertRaisesRegex(SystemExit, "Generation settings"):
            self.invoke("--skip-judge")
        self.assertEqual(
            [call.args[2] for call in self.generate.call_args_list], ["codex", "codex"]
        )

    def test_empty_paper_is_a_scored_zero(self):
        self.save_paper()
        (self.task / "paper.md").write_text("")
        self.grade.return_value = (0.0, None)
        self.invoke("--judge-only", "--task-ids", "workshop_a")
        self.invoke("--judge-only")
        self.grade.assert_called_once_with("topic", "", "judge-B")
        self.assertEqual(self.summary()["mean"], 0.0)
        self.assertEqual(self.summary()["errors"], [])

    def test_regrade_failure_cannot_inherit_old_score(self):
        self.invoke("--skip-judge", "--task-ids", "workshop_a", "--force-plan")
        self.old_grade()
        self.grade.side_effect = runner.judge.JudgeError("unavailable")
        self.generate.reset_mock()
        self.invoke("--task-ids", "workshop_a", "--force-plan")
        self.generate.assert_not_called()
        self.discover.assert_not_called()
        self.assertFalse((self.task / "reward.json").exists())
        self.assertEqual(self.summary()["errors"], ["workshop-a"])
        self.assertEqual(self.summary()["missing_ids"], [])
        self.assertIsNone(self.summary()["mean"])

    def test_manifest_excludes_pilot_and_counts_missing_task(self):
        subset = self.root / "subset.txt"
        subset.write_text("workshop_b\nworkshop_a\npilot\n")
        self.generate.side_effect = RuntimeError("interrupted")
        self.invoke("--skip-judge", "--task-ids-file", str(subset), "--limit", "2")
        self.save_paper()
        pilot = self.out / "pilot"
        pilot.mkdir()
        (pilot / "paper.md").write_text("pilot")
        (pilot / "topic.md").write_text("pilot")
        self.grade.return_value = (0.5, None)
        self.invoke("--judge-only")
        self.grade.assert_called_once_with("topic", "paper", "judge-B")
        report = self.summary()
        self.assertEqual(report["selected_ids"], ["workshop-b", "workshop-a"])
        self.assertEqual(report["scored_ids"], ["workshop-a"])
        self.assertEqual(report["missing_ids"], ["workshop-b"])
        self.assertEqual(report["errors"], ["workshop-b"])
        self.assertIsNone(report["mean"])
        with self.assertRaisesRegex(SystemExit, "differs"):
            self.invoke("--judge-only", "--task-ids", "pilot")

    def test_no_paper_no_inherited_score(self):
        self.old_grade()
        (self.task / "paper.md").unlink()
        self.invoke("--judge-only", "--task-ids", "workshop_a")
        self.grade.assert_not_called()
        self.assertEqual(self.summary()["scored"], 0)
        self.assertEqual(self.summary()["missing_ids"], ["workshop-a"])

    def test_legacy_run_requires_explicit_selection(self):
        with self.assertRaisesRegex(SystemExit, "No generation manifest"):
            self.invoke("--judge-only")
        self.grade.assert_not_called()

    def test_incompatible_cache_is_ignored(self):
        grade = self.old_grade()
        for change in (
            {"judge": None},
            {"judge": "judge-B", "protocol": "old"},
            {"judge": "judge-B", "reward": float("nan")},
        ):
            with self.subTest(change=change):
                (self.task / "reward.json").write_text(json.dumps(grade | change))
                self.assertIsNone(runner.cached_reward(self.task))
