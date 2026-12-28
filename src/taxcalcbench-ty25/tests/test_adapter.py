"""Local scoring checks and integration tests using a pinned TaxCalcBench checkout."""

import json
import os
import runpy
import tomllib
import unittest
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from taxcalcbench_ty25.adapter import (
    DATA,
    TEMPLATE,
    TaxCalcBenchTY2025Adapter,
    load_upstream,
    snapshot,
)


class ScoringTests(unittest.TestCase):
    def test_exact_label_and_duplicate_policy(self):
        score = runpy.run_path(str(TEMPLATE / "tests/score.py"))["scores"]
        expected = {"Amount": -1000}
        row = "Amount | explanation | ($1,000)"
        self.assertEqual(score(row, expected)["strict"], 1)
        for answer in [row + "\n" + row, "Other " + row, "Amount | -1000", ""]:
            self.assertEqual(score(answer, expected)["strict"], 0)
        self.assertEqual(score("Amount | x | -995", expected)["lenient"], 1)
        self.assertEqual(score("Amount | x | -994", expected)["lenient"], 0)


@unittest.skipUnless(
    os.environ.get("TAXCALCBENCH_SOURCE"),
    "Set TAXCALCBENCH_SOURCE to run integration tests",
)
class AdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / "tasks"
        self.source = Path(os.environ["TAXCALCBENCH_SOURCE"])

    def generate(self, **kwargs):
        with redirect_stdout(StringIO()):
            TaxCalcBenchTY2025Adapter(
                self.output, source_dir=self.source, **kwargs
            ).run()

    def test_selection_and_overwrite(self):
        first = "taxcalcbench-ty25-ny-003"
        options = dict(task_ids=["taxcalcbench-ty25-va-009", first], limit=1)
        self.generate(**options)
        task = self.output / first
        self.assertEqual(list(self.output.iterdir()), [task])
        original = (task / "instruction.md").read_bytes()
        stale = task / "stale"
        stale.touch()
        self.generate(**options)
        self.assertTrue(stale.exists())
        self.generate(overwrite=True, hub_release=True, **options)
        self.assertFalse(stale.exists())
        self.assertEqual(original, (task / "instruction.md").read_bytes())
        self.assertEqual(
            tomllib.loads((task / "task.toml").read_text())["task"]["version"], "1.0.0"
        )
        (task / "task.toml").unlink()
        with self.assertRaisesRegex(ValueError, "unrelated"):
            self.generate(overwrite=True, **options)
        with self.assertRaisesRegex(ValueError, "Unknown task"):
            self.generate(task_ids=["../unexpected"])
        with self.assertRaisesRegex(ValueError, "positive"):
            self.generate(limit=0)

    def test_all_cases_against_upstream(self):
        self.generate()
        snapshot(self.root, self.source)
        prompt, _, evaluator = load_upstream(self.root)
        jurisdictions = Counter()
        total_pdfs = 0
        for task in sorted(self.output.iterdir()):
            with self.subTest(task=task.name):
                cfg = tomllib.loads((task / "task.toml").read_text())
                case = self.root / DATA / cfg["metadata"]["case"]
                jurisdiction = case.name.split("-")[1]
                jurisdictions[jurisdiction] += 1
                self.assertEqual(task.name, f"taxcalcbench-{case.name}")
                self.assertEqual(cfg["task"]["name"], f"chenyuan99/{task.name}")
                self.assertTrue(cfg["task"]["authors"])
                self.assertEqual(cfg["verifier"]["environment_mode"], "separate")
                self.assertEqual(
                    cfg["verifier"]["environment"]["network_mode"], "no-network"
                )
                for folder in ("environment", "solution", "tests"):
                    for name in ("LICENSE", "CANARY.txt"):
                        self.assertEqual(
                            (task / folder / name).read_bytes(),
                            (self.root / name).read_bytes(),
                        )
                env = task / "environment"
                self.assertEqual(
                    {p.name for p in env.iterdir()},
                    {"Dockerfile", "input", "CANARY.txt", "LICENSE"},
                )
                inputs = case / "input"
                pdfs = sorted(p.name for p in inputs.glob("*.pdf"))
                total_pdfs += len(pdfs)
                self.assertEqual(
                    {p.name for p in (env / "input").iterdir()},
                    {*pdfs, "remaining_data.json"},
                )
                for src in inputs.iterdir():
                    self.assertEqual(
                        src.read_bytes(), (env / "input" / src.name).read_bytes()
                    )
                instruction = (task / "instruction.md").read_text()
                self.assertIn((self.root / "CANARY.txt").read_text(), instruction)
                self.assertTrue(
                    instruction.endswith(
                        prompt.build_ty25_tax_return_prompt(
                            jurisdiction,
                            (inputs / "remaining_data.json").read_text(),
                            pdfs,
                            case.name,
                        )
                    )
                )
                expected = json.loads((task / "tests/expected.json").read_text())
                score = runpy.run_path(str(task / "tests/score.py"))["scores"]
                xml = (case / "output.xml").read_text()
                rows = (task / "solution/solve.sh").read_text().splitlines()[3:-1]
                answer = "\n".join(rows)
                self.assertEqual(score(answer, expected)["strict"], 1)
                self.assertEqual(score("", expected)["strict"], 0)
                cases = [
                    answer,
                    "",
                    "invalid",
                    answer.replace(" | ", " | $"),
                    answer + "\n" + answer,
                    answer.replace("|", "", 1),
                ]
                key, value = next(iter(expected.items()))
                for delta in (5, 6):
                    cases.append(
                        "\n".join([f"{key} | adjusted | {value + delta}", *rows[1:]])
                    )
                for text in cases:
                    result = evaluator.evaluate(
                        text, xml, tax_year="ty25", jurisdiction=jurisdiction
                    )
                    self.assertEqual(
                        score(text, expected),
                        {
                            "strict": result.strictly_correct_return,
                            "lenient": result.lenient_correct_return,
                            "by_line": result.correct_by_line_score,
                            "lenient_by_line": result.lenient_correct_by_line_score,
                        },
                    )
        self.assertEqual(
            jurisdictions, dict.fromkeys(["us", "ca", "il", "ny", "va"], 10)
        )
        self.assertEqual(total_pdfs, 264)
