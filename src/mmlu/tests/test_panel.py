"""Audit the published paired sample without access to the inference service."""

import csv
import json
import statistics
import unittest
from collections import Counter
from decimal import Decimal
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIDES = ("original", "harbor")
ROUNDS = (1, 2, 3)


def read_rows(filename):
    with (ROOT / "evidence" / filename).open(newline="") as stream:
        return list(csv.DictReader(stream))


class PanelTest(unittest.TestCase):
    def setUp(self):
        names = (ROOT / "src/mmlu/parity-ids.txt").read_text().splitlines()
        self.assertEqual(len(set(names)), 570)
        self.pairs = set(product(ROUNDS, names))
        rows = read_rows("inference.csv")
        self.calls = {(int(r["round"]), r["task"], r["side"]): r for r in rows}
        self.assertEqual(len(rows), 3420)
        self.assertEqual(len({r["response_id_sha256"] for r in rows}), 3420)
        self.assertEqual(set(self.calls), {(*p, side) for p in self.pairs for side in SIDES})

    def test_attempts(self):
        hashes = {}
        gaps = Counter()
        for (i, name, side), row in self.calls.items():
            self.assertEqual(hashes.setdefault(name, row["request_sha256"]), row["request_sha256"])
            self.assertIn(row["reward"], ("0", "1"))
            if row["prior_events"] != "done":
                gaps[i, name] += 1
            valid = {letter + end for letter in "ABCD" for end in ("", "\n", "\r\n")}
            if json.loads(row["completion_json"]) not in valid:
                self.assertEqual(row["reward"], "0")
        self.assertEqual(Counter(i for i, _ in gaps), {1: 11, 3: 5})
        self.assertEqual(sum(gaps.values()), 17)

    def test_verifier_receipts(self):
        rows = read_rows("native.csv")
        self.assertEqual(len(rows), 1710)
        self.assertEqual(len({r["trial_id"] for r in rows}), 1710)
        self.assertEqual({(int(r["round"]), r["task"]) for r in rows}, self.pairs)
        for row in rows:
            call = self.calls[int(row["round"]), row["task"], "harbor"]
            self.assertEqual(call["reward"], row["reward"])
            self.assertEqual(len(bytes.fromhex(row["result_sha256"])), 32)

    def test_statistics(self):
        experiment, = json.loads((ROOT / "parity_experiment.json").read_text())
        metric, = experiment["metrics"]
        self.assertEqual(experiment["parity_benchmark_size"], 570)
        for side in SIDES:
            totals = Counter()
            for (i, _, s), row in self.calls.items():
                if s == side:
                    totals[i] += int(row["reward"])
            rates = [100 * totals[i] / 570 for i in ROUNDS]
            self.assertEqual(rates, metric[side + "_runs"])
            sem = statistics.stdev(rates) / len(rates) ** 0.5
            self.assertEqual(f"{statistics.mean(rates):.2f} ± {sem:.2f}", metric[side])
        metadata, = json.loads((ROOT / "adapter_metadata.json").read_text())
        cost = sum(Decimal(row["list_usd"]) for row in self.calls.values())
        self.assertEqual(cost, Decimal(metadata["harbor_adapter"][0]["parity_costs"].removeprefix("$")))
