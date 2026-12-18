"""Offline tests for oracle generation and the separate verifier."""

import os
import subprocess
import sys
import tomllib
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import generate_oracle
from mlr_bench.adapter import TEMPLATE_DIR
from parity_runner import judge


@unittest.skipUnless(find_spec("harbor"), "requires the harbor extra")
class HarborConfigTests(unittest.TestCase):
    def test_verifier_base_url_is_optional(self):
        from harbor.utils.env import resolve_env_vars

        env = tomllib.loads((TEMPLATE_DIR / "task.toml").read_text())["verifier"]["env"]
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "offline"}, clear=True):
            self.assertEqual(resolve_env_vars(env)["ANTHROPIC_BASE_URL"], "")
            os.environ["ANTHROPIC_BASE_URL"] = "https://gateway.example"
            self.assertEqual(
                resolve_env_vars(env)["ANTHROPIC_BASE_URL"], "https://gateway.example"
            )

    def test_parity_excludes_failed_calls_but_counts_empty_submissions(self):
        import httpx
        import yaml
        from harbor.models.job.config import JobConfig
        from harbor.models.trial.result import ExceptionInfo, TrialResult
        from harbor.models.verifier.result import VerifierResult
        from openai import APITimeoutError

        path = Path(__file__).with_name("mlr-bench_parity.yaml")
        job = JobConfig.model_validate(yaml.safe_load(path.read_text()))
        trial = TrialResult.model_construct(
            verifier_result=VerifierResult(rewards={"reward": 0.0})
        )
        self.assertTrue(trial.reward_valid)
        for error in (
            ValueError("LLM returned empty content"),
            APITimeoutError(request=httpx.Request("POST", "https://api.example")),
        ):
            with self.subTest(error=type(error).__name__):
                trial.exception_info = ExceptionInfo.from_exception(
                    error, override_error_policy=job.override_error_policy
                )
                self.assertFalse(trial.reward_valid)


class SubmissionTests(unittest.TestCase):
    def test_malformed_completion_does_not_stop_batch(self):
        out = Path(self.enterContext(TemporaryDirectory()))
        tasks = [
            {"task_name": "first", "task_description": "topic one"},
            {"task_name": "second", "task_description": "topic two"},
        ]
        choice = SimpleNamespace(message=SimpleNamespace(content="valid paper"))
        with (
            patch.object(generate_oracle, "ORACLE_PAPERS_DIR", out),
            patch.object(sys, "argv", ["generate_oracle.py"]),
            patch.dict(os.environ, OPENAI_API_KEY="offline"),
            patch("datasets.load_dataset", return_value=tasks),
            patch("openai.OpenAI") as client,
        ):
            client.return_value.chat.completions.create.side_effect = [
                SimpleNamespace(choices=[]),
                SimpleNamespace(choices=[choice]),
            ]
            generate_oracle.main()
        self.assertFalse((out / "first.md").exists())
        self.assertEqual((out / "second.md").read_text(), "valid paper")

    def test_collection_preserves_paper_and_marks_non_submission(self):
        workspace = Path(self.enterContext(TemporaryDirectory()))
        config = tomllib.loads((TEMPLATE_DIR / "task.toml").read_text())
        (source,) = config["artifacts"]
        paper = workspace / "research_output.md"
        (hook,) = config["verifier"]["collect"]
        command = hook["command"].replace(source, paper.name)
        subprocess.run(["sh", "-c", command], cwd=workspace, check=True)
        self.assertEqual(paper.read_text(), "")
        paper.write_text("submitted paper")
        subprocess.run(["sh", "-c", command], cwd=workspace, check=True)
        self.assertEqual(paper.read_text(), "submitted paper")

    def test_missing_artifact_produces_no_reward(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        (root / "task_description.md").write_text("topic")
        paper = root / "research_output.md"
        reward = root / "logs" / "reward.txt"
        paths = {
            judge.__file__: root / "judge.py",
            "/workspace/research_output.md": paper,
            "/logs/verifier": reward.parent,
        }
        with (
            patch.object(judge, "Path", side_effect=paths.__getitem__),
            patch.object(judge, "review_paper") as review,
        ):
            paper.touch()
            self.assertEqual(judge.main(), 0)
            self.assertEqual(float(reward.read_text()), 0.0)
            paper.unlink()
            self.assertNotEqual(judge.main(), 0)
            self.assertFalse(reward.exists())
            review.assert_not_called()
