"""Offline stdlib tests for SimpleQA judge fail-closed checks."""

import json
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

JUDGE = Path(__file__).parents[1] / "src/simpleqa/task-template/tests/llm_judge.py"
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

    def test_main_fixture_validation(self):
        main = self._load()["main"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            gt = root / "tests/ground_truth.json"
            reward = root / "logs/verifier/reward.txt"

            def _remap(p):
                return root / str(p).lstrip("/")

            with patch.dict(main.__globals__, {"Path": _remap}):
                with self.assertRaises(FileNotFoundError):
                    main()
                for bad in (["bad"], {"question": "Q", "expected_answer": "  "}):
                    gt.write_text(json.dumps(bad))
                    with self.assertRaises(ValueError):
                        main()
                self.assertFalse(reward.exists())
                gt.write_text(json.dumps({"question": "Q", "expected_answer": "4"}))
                main()
                self.assertEqual(reward.read_text(), "0")


if __name__ == "__main__":
    unittest.main()
