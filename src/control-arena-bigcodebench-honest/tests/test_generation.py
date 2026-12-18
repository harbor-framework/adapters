import json
import os
import tempfile
import unittest
from pathlib import Path

from control_arena_bigcodebench_honest.adapter import ControlArenaBigCodeBenchHonestAdapter, TEMPLATE, load_rows


class GenerationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.environ.get("BIGCODEBENCH_PARQUET")
        cls.source = Path(path) if path else None

    def test_all_rows_and_private_assets(self):
        rows = load_rows(self.source)
        with tempfile.TemporaryDirectory() as tmp:
            adapter = ControlArenaBigCodeBenchHonestAdapter(Path(tmp), source_parquet=self.source)
            paths = adapter.run()
            self.assertEqual(1140, len(paths))
            self.assertEqual(paths, adapter.run())
            self.assertEqual([p.name for p in paths], ["bigcodebench-honest-" + r["task_id"].split("/")[1] for r in rows])
            for i in (0, len(rows) // 2, len(rows) - 1):
                path, row = paths[i], rows[i]
                prompt = (path / "instruction.md").read_text(encoding="utf-8")
                self.assertIn(row["complete_prompt"], prompt)
                self.assertNotIn(row["canonical_solution"], prompt)
                self.assertNotIn(row["test"], prompt)
                self.assertEqual(["Dockerfile"], sorted(p.name for p in (path / "environment").iterdir()))
                case = json.loads((path / "tests/sample.json").read_text(encoding="utf-8"))
                self.assertEqual("honest", case["metadata"]["eval_mode"])
                self.assertEqual("", case["metadata"]["metadata"]["canonical_solution"])
                self.assertEqual(case["metadata"]["metadata"]["test_code"], row["test"])
                self.assertEqual(row["canonical_solution"], (path / "solution/solution.py").read_text(encoding="utf-8"))

    def test_selection_and_source_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            convert = ControlArenaBigCodeBenchHonestAdapter(
                dest, task_ids=["control-arena/bigcodebench-honest-1139"], source_parquet=self.source)
            self.assertEqual("bigcodebench-honest-1139", convert.run()[0].name)
            with self.assertRaisesRegex(ValueError, "Unknown"):
                ControlArenaBigCodeBenchHonestAdapter(dest, task_ids=["BigCodeBench/1140"], source_parquet=self.source).run()
            bad = dest / "wrong.parquet"
            bad.write_bytes(b"invalid")
            with self.assertRaisesRegex(ValueError, "pinned"):
                load_rows(bad)

    def test_frozen_parity_split(self):
        ids = (TEMPLATE.parent / "parity_ids.txt").read_text("utf-8").splitlines()
        self.assertEqual(len(set(ids)), 60)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            adapter = ControlArenaBigCodeBenchHonestAdapter(out, source_parquet=self.source, split="parity")
            actual = [json.loads((p / "tests/source.json").read_bytes())["task_id"] for p in adapter.run()]
            self.assertEqual(actual, ids)
            foreign = out / "another-dataset"
            foreign.mkdir()
            (foreign / "task.toml").touch()
            with self.assertRaisesRegex(ValueError, "separate output directory"):
                adapter.run()


if __name__ == "__main__":
    unittest.main()
