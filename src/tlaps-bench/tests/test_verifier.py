"""Exercise the checker protocol's timeout and error paths deterministically."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import patch

from tlaps_bench.adapter import TEMPLATE

REPO = os.environ.get("TLAPS_BENCH_REPO")


@unittest.skipUnless(REPO, "Set TLAPS_BENCH_REPO to a TLAPS-Bench checkout")
class VerifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(sys, "path", [str(Path(REPO) / "src"), *sys.path]):
            spec = spec_from_file_location("verify", TEMPLATE / "tests/verify.py")
            cls.checker = module_from_spec(spec)
            spec.loader.exec_module(cls.checker)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.checker.LOGS = Path(tmp.name)
        self.target = self.checker.LOGS / "Input.tla"
        self.target.touch()
        self.policy = self.checker.VerificationPolicy.create(600, ("Unit",)).as_dict()

    def check(self, text, code=3, policy=None, module=None):
        metrics = dict(
            policy=policy or self.policy,
            wall_secs=600,
            cpu_secs=30,
            cpu_source="getrusage_self_and_reaped_children",
            cpu_complete=True,
        )
        if module is not None:
            text += self.checker.MODULE_RESULT_PREFIX
            text += json.dumps(dict(module, verification=metrics)) + "\n"
        stdout = text + self.checker.VERIFICATION_RESULT_PREFIX + json.dumps(metrics)
        proc = subprocess.CompletedProcess([], code, stdout)
        with (
            patch.dict(os.environ, TLAPS_VERIFICATION_POLICY=json.dumps(self.policy)),
            patch.object(subprocess, "run", return_value=proc),
            redirect_stdout(io.StringIO()),
        ):
            return self.checker.verify(self.target)

    def test_timeout_during_either_sany_pass_is_scored(self):
        for status in ("valid", "unavailable"):
            with self.subTest(status=status):
                code = self.check(
                    f"SANY-STATUS: {status}\nCHECK-TIMEOUT: budget exhausted\n"
                )
                self.assertEqual(code, 1)
                data = json.loads((self.checker.LOGS / "reward.json").read_bytes())
                self.assertEqual(data["trusted_proof_units"], 0)
                self.assertEqual(data["proof_units"], 1)

    def test_timeout_keeps_independently_proved_targets(self):
        ids = ("First", "Second")
        self.policy = self.checker.VerificationPolicy.create(600, ids).as_dict()
        proved = dict(
            kind="target",
            unit_id="First",
            theorem_name="First",
            line_start=1,
            line_end=2,
            raw_verdict="PASS",
            dependencies=[],
            tlapm_exit=0,
            missing_proofs=0,
            obligation_failed=False,
            obligations=1,
            trusted=True,
        )
        pending = dict(
            proved,
            unit_id="Second",
            theorem_name="Second",
            line_start=3,
            line_end=4,
            raw_verdict="NOT_STARTED",
            tlapm_exit=None,
            missing_proofs=None,
            obligation_failed=None,
            obligations=None,
            trusted=False,
        )
        module = dict(
            schema_version=2,
            sany_status="valid",
            proof_unit_ids=ids,
            units=[proved, pending],
            trusted_unit_ids=["First"],
            trusted_proof_unit_ids=["First"],
            complete=False,
            budget_exhausted=True,
        )
        status = "SANY-STATUS: valid\nCHECK-TIMEOUT: budget exhausted\n"
        self.assertEqual(self.check(status, module=module), 1)
        data = json.loads((self.checker.LOGS / "reward.json").read_bytes())
        self.assertEqual(data["reward"], 0.5)
        self.assertEqual(data["proof_units"], 2)
        # The first proof would cease to be trusted if it relied on the second.
        proved["dependencies"] = ["Second"]
        with self.assertRaisesRegex(ValueError, "dependency-closed"):
            self.check(status, module=module)

    def test_missing_submission_is_an_ordinary_failure(self):
        self.target.unlink()
        with (
            patch.dict(os.environ, TLAPS_VERIFICATION_POLICY=json.dumps(self.policy)),
            patch.object(subprocess, "run") as check,
            redirect_stderr(io.StringIO()),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(self.checker.verify(self.target), 1)
        check.assert_not_called()
        data = json.loads((self.checker.LOGS / "reward.json").read_bytes())
        self.assertEqual(data["reward"], 0)
        self.assertEqual(data["proof_units"], 1)

    def test_missing_or_ambiguous_records_are_checker_errors(self):
        for line in (
            "SANY-STATUS: unavailable\n",
            "SANY-STATUS: valid\nMODULE-RESULT: {}\n",
            "SANY-STATUS: valid\nSANY-STATUS: invalid\n",
            "CHECK-TIMEOUT: budget exhausted\n",
        ):
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.check(line)
        self.assertFalse((self.checker.LOGS / "reward.json").exists())

    def test_rejects_substituted_verification_budget(self):
        policy = self.checker.VerificationPolicy.create(1200, ("Unit",)).as_dict()
        with self.assertRaisesRegex(ValueError, "Unexpected verification policy"):
            self.check(
                "SANY-STATUS: unavailable\nCHECK-TIMEOUT: budget exhausted\n",
                policy=policy,
            )
