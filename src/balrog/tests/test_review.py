"""Review regressions independent of Docker, credentials and provider availability."""
import json
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from balrog import adapter, metric, suite
from balrog.limits import DEADLINES


class ReviewTests(unittest.TestCase):
    def test_interrupted_attempt_records_failure_and_stops(self):
        import sys
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts"), *sys.path]):
            from run_attempts import run_command
        with TemporaryDirectory() as temp, patch("subprocess.run", side_effect=KeyboardInterrupt):
            run = Path(temp)
            with self.assertRaises(KeyboardInterrupt):
                run_command(["example"], run, "sample")
            self.assertEqual(json.loads((run / "failure.json").read_text())["return_code"], 130)
            self.assertFalse((run / "completed.json").exists())

    def test_environment_mean_is_not_flat_mean(self):
        rows = [{"environment_id": i, "episode_complete": int(i != 3), "reward": int(i == 1)}
                for i, name in enumerate(metric.ENVIRONMENTS) for _ in range(suite.COUNTS[name])]
        result = metric.compute(rows)
        self.assertEqual(result["balrog_score"], 1/6)
        self.assertEqual(result["graded"], 255)
        self.assertEqual(result["completed"], 245)
        self.assertNotIn("balrog_score", metric.compute(rows[:50]))
        self.assertNotIn("balrog_score", metric.compute(rows + [None]))
        for field, value in [("environment_id", -1), ("episode_complete", 3), ("reward", float("nan"))]:
            with self.assertRaises(ValueError):
                metric.compute([{**rows[0], field: value}])

    def test_frozen_boxoban_maps(self):
        cases = suite.load_environment_manifest("minihack")["cases"]
        lengths = [len(c["oracle"]["actions"]) for c in cases if "Boxoban" in c["episode"]["task"]]
        self.assertEqual(lengths, [49, 65, 45, 42, 30, 76, 63, 40, 76, 60])
        self.assertEqual(cases[0]["map"]["file"], "hard/001.txt")
        self.assertEqual(cases[0]["map"]["level"], 577)
        self.assertTrue(all(c["episode"]["expected_max_steps"] == 100 for c in cases))

    def test_nle_partial_references_have_verified_digests(self):
        cases = suite.load_environment_manifest("nle")["cases"]
        refs = [c["reference"] for c in cases]
        self.assertEqual(sum(len(r["actions"]) for r in refs), 49451)
        self.assertEqual(sum(r["expected_terminated"] for r in refs), 1)
        for item in refs:
            self.assertTrue(0 < item["expected_progression"] < 1)
            self.assertRegex(item["transition_sha256"], "^[0-9a-f]{64}$")

    def test_generator_default_and_plan_are_bound(self):
        generator = adapter.BALROGAdapter(Path("unused"))
        self.assertEqual(generator.environments, ["all"])
        self.assertEqual(len(suite.select_suite_cases(generator.environments)), 255)
        plan = json.loads((Path(__file__).parents[1] / "parity/plan.proposed.json").read_text(encoding="utf-8"))
        self.assertEqual(plan["primary_experiment"]["formal_outer_episode_timeout_seconds_by_environment"], DEADLINES)
        self.assertEqual(plan["schedule"]["formal_episodes"], 6 * len(suite.select_suite_cases(["all"], "parity")))
