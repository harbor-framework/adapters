import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from gsm8k import parity


class RecoveryTest(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name)
        self.args = SimpleNamespace(source=path / "input", scorer=None, split="test", task_ids="", profile=path / "profile",
                                    output=path / "ledger", resume=False)
        self.args.source.touch()
        self.args.profile.write_text(json.dumps(dict(model="stub", temperature=0, max_completion_tokens=8,
                                                     timeout_seconds=5)))
        examples = [SimpleNamespace(task_name=str(i), question=str(i), line_sha256=str(i), upstream_answer="A")
                    for i in range(8)]
        self.enterContext(patch.object(parity, "read_source", return_value=examples))
        self.enterContext(patch.object(parity, "load_reference", return_value=(None, lambda c, _: c == "A")))
        self.calls = []

    def stub(self, question, profile):
        self.calls.append(question)
        if len(self.calls) == 4:
            raise TimeoutError
        return {"model": profile["model"], "completion": "invalid" if question == "0" else "A"}

    def events(self):
        return [json.loads(line) for line in self.args.output.read_text().splitlines()]

    def test_timeout_then_resume(self):
        with patch.object(parity, "complete", self.stub):
            with self.assertRaises(TimeoutError):
                parity.original_side(self.args)
            failure = self.events()[-1]
            self.assertEqual((failure["task_name"], failure["error"]), ("3", "TimeoutError"))
            prefix = self.args.output.read_bytes()
            self.args.resume = True
            parity.original_side(self.args)
            parity.original_side(self.args)
            self.assertTrue(self.args.output.read_bytes().startswith(prefix))
            self.assertEqual(self.calls, list("012334567"))
            scores = [e for e in self.events() if e["status"] == "scored"]
            self.assertEqual([e["reward"] for e in scores], [0] + [1] * 7)
            self.assertEqual(scores[3]["attempt"], 2)

    def test_profile_drift(self):
        with patch.object(parity, "complete", self.stub):
            with self.assertRaises(TimeoutError):
                parity.original_side(self.args)
            self.args.resume = True
            self.args.profile.write_text(self.args.profile.read_text().replace("stub", "other"))
            with self.assertRaises(ValueError):
                parity.original_side(self.args)
            self.assertEqual(len(self.calls), 4)

    def test_parity_and_explicit_selection(self):
        self.args.split = "parity"
        with patch.object(parity, "parity_ids", return_value=["2", "5"]), patch.object(parity, "complete", self.stub):
            parity.original_side(self.args)
            self.assertEqual(self.calls, ["2", "5"])
            self.args.output = self.args.output.with_name("explicit")
            self.args.task_ids = "gsm8k/1"
            parity.original_side(self.args)
            self.assertEqual(self.calls, ["2", "5", "1"])
