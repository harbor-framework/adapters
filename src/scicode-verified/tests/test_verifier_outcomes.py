"""Check infrastructure versus score through the actual generated shell entrypoint."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


TEMPLATE = (
    Path(__file__).resolve().parents[1]
    / "src/scicode_verified/task-template/tests"
)


class VerifierOutcomes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        temp = Path(self.tmp.name)
        self.tests = temp / "tests"
        self.app = temp / "app"
        self.logs = temp / "logs"
        for path in (self.tests, self.app, self.logs):
            path.mkdir()
        for name in ("test.sh", "test_outputs.py"):
            shutil.copyfile(TEMPLATE / name, self.tests / name)

        def fixture(path, content):
            path.write_bytes(content)
            return hashlib.md5(content).hexdigest()

        self.h5 = self.app / "test_data.h5"
        self.manifest = self.tests / "manifest.json"
        self.manifest.write_text(json.dumps({
            "h5_md5": fixture(self.h5, b"synthetic targets"),
            "problems_test_jsonl_md5": fixture(
                self.tests / "problems_test.jsonl", b"{}\n"
            ),
        }))
        (self.tests / "problem_data.json").write_text(json.dumps({
            "problem_id": "synthetic", "sub_steps": [{"step_number": "1.1"}],
        }))
        self.env = {
            **os.environ,
            "SCV_APP_DIR": str(self.app),
            "SCV_H5_PATH": str(self.h5),
            "SCV_TESTS_DIR": str(self.tests),
            "SCV_GRADING_ENVS": f"local:{sys.executable}",
            "SCV_REWARD_PATH": str(self.logs / "reward.json"),
        }

    def run_verifier(self):
        return subprocess.run(
            ["bash", self.tests / "test.sh"], env=self.env,
            text=True, capture_output=True, check=False,
        )

    def assert_verifier_error(self, detail):
        for name in ("reward.json", "reward.txt", "metrics.json"):
            (self.logs / name).write_text("stale")
        proc = self.run_verifier()
        self.assertNotEqual(proc.returncode, 0, proc)
        self.assertIn(detail, proc.stdout + proc.stderr)
        self.assertEqual(list(self.logs.iterdir()), [])

    def test_missing_targets_is_not_wrong_answer(self):
        self.h5.unlink()
        self.assert_verifier_error("missing mounted")

    def test_mismatched_targets_is_not_wrong_answer(self):
        self.h5.write_bytes(b"different targets")
        self.assert_verifier_error("MD5 mismatch")

    def test_missing_grading_environment_is_not_wrong_answer(self):
        self.env["SCV_GRADING_ENVS"] = "local:/nonexistent/python"
        self.assert_verifier_error("grading env missing")

    def test_malformed_manifest_is_not_wrong_answer(self):
        self.manifest.write_text("not JSON")
        self.assert_verifier_error("Verifier failed:")

    def test_empty_submission_on_valid_inputs_is_scored_zero(self):
        proc = self.run_verifier()
        self.assertEqual(proc.returncode, 0, proc)
        self.assertEqual(json.loads((self.logs / "reward.json").read_text()), {"reward": 0})
        metrics = json.loads((self.logs / "metrics.json").read_text())
        self.assertTrue(metrics["md5_verified"])
        self.assertEqual(metrics["total_steps"], 1)
