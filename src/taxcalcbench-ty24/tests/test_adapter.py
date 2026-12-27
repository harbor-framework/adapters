"""Integration checks against a local checkout of the pinned TaxCalcBench revision."""

import json
import os
import runpy
import subprocess
import sys
import tomllib
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from taxcalcbench_ty24.adapter import DATA, PIN, TaxCalcBenchTY2024Adapter


@unittest.skipUnless(
    os.environ.get("TAXCALCBENCH_SOURCE"), "See README for upstream checkout"
)
class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path(os.environ["TAXCALCBENCH_SOURCE"]).resolve()
        revision = subprocess.check_output(
            ["git", "-C", cls.source, "rev-parse", "HEAD"], text=True
        ).strip()
        if revision != PIN:
            raise ValueError(f"Check out {PIN} before testing the upstream evaluator")

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = Path(tmp.name) / "tasks"

    def generate(self, **kwargs):
        with redirect_stdout(StringIO()):
            TaxCalcBenchTY2024Adapter(
                self.output, source_dir=self.source, **kwargs
            ).run()

    def test_selection_and_overwrite(self):
        first = "taxcalcbench-ty24-017"
        selected = dict(task_ids=["taxcalcbench-ty24-051", first], limit=1)
        self.generate(**selected)
        self.assertEqual(list(self.output.iterdir()), [self.output / first])
        task = self.output / first
        original = (task / "task.toml").read_bytes()
        extra = task / "stale"
        extra.touch()
        self.generate(**selected)
        self.assertTrue(extra.exists())
        self.generate(overwrite=True, **selected)
        self.assertFalse(extra.exists())
        self.assertEqual((task / "task.toml").read_bytes(), original)
        (task / "task.toml").unlink()
        with self.assertRaisesRegex(ValueError, "unrelated"):
            self.generate(overwrite=True, **selected)
        with self.assertRaisesRegex(ValueError, "Unknown"):
            self.generate(task_ids=["../unexpected"])
        with self.assertRaisesRegex(ValueError, "positive"):
            self.generate(limit=0)

    def test_generated_tasks_against_upstream(self):
        sys.path.insert(0, str(self.source))
        self.addCleanup(sys.path.remove, str(self.source))
        from tax_calc_bench.tax_return_evaluator import TaxReturnEvaluator

        evaluator = TaxReturnEvaluator()
        self.generate()
        tasks = sorted(self.output.iterdir())
        self.assertEqual(len(tasks), 51)
        for i, task in enumerate(tasks, 1):
            with self.subTest(task=task.name):
                self.assertEqual(task.name, f"taxcalcbench-ty24-{i:03d}")
                config = tomllib.loads((task / "task.toml").read_text())
                self.assertEqual(config["task"]["name"], f"chenyuan99/{task.name}")
                self.assertEqual(config["verifier"]["environment_mode"], "separate")
                case = self.source / DATA / config["metadata"]["case"]
                env = task / "environment"
                self.assertEqual(
                    {f.name for f in env.iterdir()},
                    {"input.json", "Dockerfile", "CANARY.txt", "LICENSE"},
                )
                self.assertEqual(
                    (env / "input.json").read_bytes(),
                    (case / "input.json").read_bytes(),
                )
                for folder in ("environment", "solution", "tests"):
                    for file in ("CANARY.txt", "LICENSE"):
                        self.assertEqual(
                            (task / folder / file).read_bytes(),
                            (self.source / file).read_bytes(),
                        )
                self.assertIn(
                    (env / "CANARY.txt").read_text(),
                    (task / "instruction.md").read_text(),
                )

                expected = json.loads((task / "tests/expected.json").read_text())
                self.assertEqual(len(expected), 19)
                score = runpy.run_path(str(task / "tests/score.py"))["scores"]
                xml = (case / "output.xml").read_text()
                reference = (task / "solution/solve.sh").read_text().splitlines()[3:-1]
                answer = "\n".join(reference)
                self.assertEqual(score(answer, expected)["strict"], 1)
                self.assertEqual(score("", expected)["strict"], 0)
                key, value = next(iter(expected.items()))
                samples = [answer, "", "invalid", answer.replace(" | ", " | $")]
                for delta in (5, 6):
                    samples.append(
                        "\n".join(
                            [f"{key} | adjusted | {value + delta}", *reference[1:]]
                        )
                    )
                for text in samples:
                    result = evaluator.evaluate(text, xml, tax_year="ty24")
                    self.assertEqual(
                        score(text, expected),
                        {
                            "strict": result.strictly_correct_return,
                            "lenient": result.lenient_correct_return,
                            "by_line": result.correct_by_line_score,
                            "lenient_by_line": result.lenient_correct_by_line_score,
                        },
                    )
