"""Offline stdlib tests for SimpleQA judge fail-closed checks."""

import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

TESTS_DIR = Path(__file__).parents[1] / "src/simpleqa/task-template/tests"
JUDGE = TESTS_DIR / "llm_judge.py"
TEST_SH = TESTS_DIR / "test.sh"
OK_MSG = NS(type="message", status="completed", content=[])


def _resp(status="completed", error=None, incomplete=None, output=None, text="A"):
    out = [NS(type="reasoning", status=None), OK_MSG] if output is None else output
    return NS(
        status=status,
        error=error,
        incomplete_details=incomplete,
        output=out,
        output_text=text,
    )


class SimpleQAJudgeTests(unittest.TestCase):
    def _load(self, resp=None):
        def _openai(**_):
            return NS(responses=NS(create=lambda **__: resp))

        with patch.dict(sys.modules, {"openai": NS(OpenAI=_openai)}):
            return runpy.run_path(str(JUDGE))

    def test_grade_answer_transport_and_refusal(self):
        ok = self._load(_resp())["grade_answer"]("2+2?", "4", "4")
        self.assertEqual(ok, ("CORRECT", 1.0))
        refusal = NS(type="message", status="completed", content=[NS(type="refusal")])
        for bad in (
            _resp(status="incomplete"),
            _resp(error="boom"),
            _resp(incomplete={"reason": "max_output_tokens"}),
            _resp(output=[NS(type="message", status=None, content=[])]),
            _resp(output=[NS(type="reasoning", status="incomplete")]),
            _resp(output=[refusal]),
            _resp(text="  "),
        ):
            with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                self._load(bad)["grade_answer"]("2+2?", "4", "4")

    def test_main_fixture_validation_and_stale_rewards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "workspace").mkdir()
            gt = root / "tests/ground_truth.json"
            answer = root / "workspace/answer.txt"
            verifier = root / "logs/verifier"
            reward_txt = verifier / "reward.txt"
            reward_json = verifier / "reward.json"

            def _remap(p):
                return root / str(p).lstrip("/")

            def _seed_stale():
                verifier.mkdir(parents=True, exist_ok=True)
                reward_txt.write_text("1")
                reward_json.write_text('{"reward": 1}')

            main = self._load()["main"]
            with patch.dict(main.__globals__, {"Path": _remap}):
                _seed_stale()
                with self.assertRaises(FileNotFoundError):
                    main()
                self.assertFalse(reward_txt.exists())
                self.assertFalse(reward_json.exists())

                for bad in (["bad"], {"question": "Q", "expected_answer": "  "}):
                    gt.write_text(json.dumps(bad))
                    with self.assertRaises(ValueError):
                        main()
                self.assertFalse(reward_txt.exists())

                gt.write_text(json.dumps({"question": "Q", "expected_answer": "4"}))
                main()
                self.assertEqual(reward_txt.read_text(), "0")

            # Reused directory with incomplete judge reply leaves no stale reward files.
            answer.write_text("5")
            _seed_stale()
            incomplete_main = self._load(_resp(status="incomplete"))["main"]
            with (
                patch.dict(incomplete_main.__globals__, {"Path": _remap}),
                self.assertRaises(RuntimeError),
            ):
                incomplete_main()
            self.assertFalse(reward_txt.exists())
            self.assertFalse(reward_json.exists())

            # Reused directory with completed B verdict writes 0 and drops stale reward.json.
            _seed_stale()
            b_main = self._load(_resp(text="B"))["main"]
            with patch.dict(b_main.__globals__, {"Path": _remap}):
                b_main()
            self.assertEqual(reward_txt.read_text(), "0")
            self.assertFalse(reward_json.exists())

    def test_shell_clears_stale_rewards_before_pip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            verifier = root / "logs/verifier"
            verifier.mkdir(parents=True)
            reward_txt = verifier / "reward.txt"
            reward_json = verifier / "reward.json"
            reward_txt.write_text("1")
            reward_json.write_text('{"reward": 1}')

            bin_dir = root / "bin"
            bin_dir.mkdir()
            stub_pip = bin_dir / "pip"
            stub_pip.write_text("#!/bin/bash\nexit 1\n")
            stub_pip.chmod(0o755)

            script = root / "test.sh"
            script.write_text(
                TEST_SH.read_text().replace("/logs/verifier", str(verifier))
            )
            env = {**os.environ, "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}"}
            proc = subprocess.run(
                ["bash", str(script)], check=False, env=env, capture_output=True
            )

            self.assertNotEqual(proc.returncode, 0)
            self.assertFalse(reward_txt.exists())
            self.assertFalse(reward_json.exists())


if __name__ == "__main__":
    unittest.main()
