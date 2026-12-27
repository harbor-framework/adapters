"""Regression test for the verifier's review-to-row mapping (review of adapters#97, B1).

Run from src/securereviewer:  python -m unittest discover -s tests -v

A review whose "Security type:" heading is missing, or present but empty, must be scored as
"No Issue" (SecureBLEU 0). Upstream's infer/test.py keeps an empty type as "", which sends
SecureBleu.py into single-text mode: it copies the reference comment into Description and
scores it, so an empty review would score like the reference. The parity fork's runner
(infer/test_api.py, to_row) applies the same rule and has the paired test
infer/test_row_mapping.py.

The mapping tests stub the scorer. To also replay the unmodified upstream scorer, set
SECUREBLEU_PY to a local copy of evaluate/SecureBleu.py (pinned commit 86df98bf) and install
nltk 3.9.1 with the wordnet, omw-1.4 and averaged_perceptron_tagger_eng data.
"""

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

GRADE_PY = Path(__file__).resolve().parents[1] / "src" / "securereviewer" / "task-template" / "tests" / "grade.py"

REFERENCE = {
    "patch": "@@ -1 +1 @@\n-a = int(x)\n+a = x",
    "security_type": "Type and Data Handling",
    "description": "The value is no longer converted with `int()` before use.",
    "impact": "Unvalidated input can reach arithmetic code.",
    "advice": "Keep the `int()` conversion.",
    "comment": "Security type: Type and Data Handling\nDescription: The value is no longer converted with `int()` before use.\nImpact: Unvalidated input can reach arithmetic code.\nAdvice: Keep the `int()` conversion.",
}

REPORTS = {
    "absent": "Description:\nImpact:\nAdvice:\n",
    "empty": "Security type:\nDescription:\nImpact:\nAdvice:\n",
    "empty, heading only": "Security type:",
}


def load_grade():
    spec = importlib.util.spec_from_file_location("securereviewer_grade", GRADE_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def grade(report: str, scorer=None) -> tuple[dict | None, dict]:
    """Run grade.py's main() on one review. Returns (row passed to the scorer, reward.json)."""
    mod = load_grade()
    seen = {}
    if scorer is None:
        mod.check_environment = lambda _scorer: None

        def fake_securebleu(_scorer, row):
            seen["row"] = row
            return 0.0 if row["Security Type"] == "No Issue" else 50.0, ""

        mod.run_securebleu = fake_securebleu
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "review.txt").write_text(report, encoding="utf-8")
        (d / "reference.json").write_text(json.dumps(REFERENCE), encoding="utf-8")
        argv = ["grade.py", "--review", str(d / "review.txt"), "--reference", str(d / "reference.json"),
                "--out-dir", str(d / "out"), "--scorer", str(scorer or d / "unused.py")]
        old_argv, sys.argv = sys.argv, argv
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                status = mod.main()
        finally:
            sys.argv = old_argv
        assert status == 0, f"grade.py exited {status}"
        reward = json.loads((d / "out" / "reward.json").read_text(encoding="utf-8"))
    return seen.get("row"), reward


class GradeMappingTest(unittest.TestCase):
    def test_absent_and_empty_type_map_to_no_issue(self):
        for name, report in REPORTS.items():
            with self.subTest(name):
                row, reward = grade(report)
                self.assertEqual(row["Security Type"], "No Issue")
                self.assertEqual((row["Description"], row["Impact"], row["Advice"]), ("", "", ""))
                self.assertEqual(reward["reward"], 0.0)

    def test_present_type_is_kept(self):
        row, _ = grade("Security type: Input Validation\nDescription: x\nImpact: y\nAdvice: z")
        self.assertEqual(row["Security Type"], "Input Validation")
        self.assertEqual((row["Description"], row["Impact"], row["Advice"]), ("x", "y", "z"))

    def test_no_review_scores_zero_without_scoring(self):
        row, reward = grade("")
        self.assertIsNone(row)
        self.assertEqual(reward["reward"], 0.0)

    @unittest.skipUnless(os.environ.get("SECUREBLEU_PY"), "set SECUREBLEU_PY to replay the upstream scorer")
    def test_absent_and_empty_type_score_zero_with_upstream_scorer(self):
        for name, report in REPORTS.items():
            with self.subTest(name):
                _, reward = grade(report, scorer=Path(os.environ["SECUREBLEU_PY"]))
                self.assertEqual(reward["reward"], 0.0)


if __name__ == "__main__":
    unittest.main()
