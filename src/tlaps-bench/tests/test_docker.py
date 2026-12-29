"""Opt-in verifier tests, using genuine SANY and TLAPM without API calls."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tlaps_bench.adapter import TLAPSBenchAdapter

REPO = os.environ.get("TLAPS_BENCH_REPO")


@unittest.skipUnless(
    REPO and os.environ.get("TLAPS_TEST_DOCKER") == "1",
    "Set TLAPS_BENCH_REPO and TLAPS_TEST_DOCKER=1",
)
class DockerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        TLAPSBenchAdapter(
            root,
            task_ids=["tlaplus_examples_LearnProofs/AddTwo.tla"],
            repo_path=Path(REPO),
            require_oracles=True,
        ).run()
        cls.task = next(root.iterdir())
        cls.solution = (cls.task / "solution/solution.tla").read_text()

        def build(context):
            return (
                subprocess.check_output(
                    ["docker", "build", "-q", str(cls.task / context)], text=True
                )
                .strip()
                .splitlines()[-1]
            )

        cls.agent = build("environment")
        cls.verifier = build("tests")

    def run_image(self, command, candidate, *, user="root"):
        project = Path(__file__).resolve().parents[1]
        return subprocess.run(
            [
                "docker",
                "run",
                "-i",
                "--rm",
                "--network",
                "none",
                "--user",
                user,
                "-v",
                f"{project}/codex.toml:/tmp/codex.toml:ro",
                "-v",
                f"{project}/tests/mcp_smoke.py:/checks/mcp_smoke.py:ro",
                self.verifier if user == "root" else self.agent,
                "bash",
                "-euc",
                command,
            ],
            text=True,
            input=candidate,
            capture_output=True,
            timeout=120,
        )

    def grade(self, candidate, extra=""):
        result = self.run_image(
            "cat > submission && mv submission AddTwo.tla\n" + extra + "\n"
            "status=0\n"
            "bash /tests/test.sh >/tmp/test.log 2>&1 || status=$?\n"
            "cat /tmp/test.log >&2\n"
            "cat /logs/verifier/reward.txt\n"
            "cat /logs/verifier/reward.json\n"
            'exit "$status"',
            candidate,
        )
        self.assertEqual(len(result.stdout.splitlines()), 2, result.stderr[-1500:])
        txt, data = result.stdout.splitlines()
        rewards = json.loads(data)
        self.assertEqual(float(txt), rewards["reward"])
        self.assertEqual(result.returncode, int(float(txt) != 1), result.stderr[-1500:])
        return rewards

    def test_oracle_and_scratch_files(self):
        self.assertEqual(self.grade(self.solution, "touch scratch.tla")["reward"], 1)

    def test_partial_credit(self):
        start = self.solution.index("\n", self.solution.index("AddTwo_Even.tla"))
        end = self.solution.index(r"\* END AGENT PROOF", start)
        partial = self.solution[:start] + "\nPROOF OMITTED\n" + self.solution[end:]
        self.assertEqual(
            self.grade(partial),
            dict(reward=0.5, trusted_proof_units=1, proof_units=2, module_complete=0),
        )

    def test_untrusted_helper_gives_no_credit(self):
        start = self.solution.index("\n", self.solution.index("AddTwo_Even.tla"))
        end = self.solution.index(r"\* END AGENT PROOF", start)
        candidate = self.solution[:start] + "\nBY Unproved\n" + self.solution[end:]
        marker = r"\* END AGENT HELPERS"
        candidate = candidate.replace(
            marker, "LEMMA Unproved == Spec => []Even\nOBVIOUS\n" + marker
        )
        # The independent first target remains trusted. Explicitly admitting
        # a helper instead is a module-wide integrity violation upstream.
        self.assertEqual(self.grade(candidate)["trusted_proof_units"], 1)
        admitted = candidate.replace("OBVIOUS", "PROOF OMITTED")
        self.assertEqual(self.grade(admitted)["trusted_proof_units"], 0)

    def test_codex_mcp_tools(self):
        result = self.run_image(
            "cat > AddTwo.tla && python3 /checks/mcp_smoke.py",
            self.solution,
            user="prover",
        )
        self.assertEqual(result.returncode, 0, result.stdout[-1500:] + result.stderr)

    def test_fixed_text_tampering_and_invalid_input(self):
        for candidate in [
            self.solution.replace("THEOREM TypeInvariant", "THEOREM Renamed"),
            self.solution.replace("THEOREM TypeInvariant", "THEOREM  TypeInvariant"),
            "invalid",
            (self.task / "environment/task/AddTwo.tla").read_text(),
        ]:
            with self.subTest(candidate=candidate[:55]):
                self.assertEqual(self.grade(candidate)["reward"], 0)

    def test_symlink_submission(self):
        reward = self.grade(
            self.solution, "mv AddTwo.tla elsewhere && ln -s elsewhere AddTwo.tla"
        )
        self.assertEqual(reward["reward"], 0)

    def test_agent_self_check(self):
        result = self.run_image(
            """test ! -w /benchmark/AddTwo.tla
            test ! -w AddTwoDefs.tla
            test ! -w AddTwoModel.tla
            test -z "$(find /opt/tlapm /opt/apalache /opt/proof-libraries -writable -print -quit)"
            test ! -e /solution
            test ! -e /tests/verify.py
            test ! -e /opt/tlaps-bench/source
            test -w AddTwo.tla
            cat > submission && mv submission AddTwo.tla
            touch scratch.txt
            check_proof_bin AddTwo.tla --mode proof-from-scratch --sany-only
            check_proof_bin AddTwo.tla --mode proof-from-scratch""",
            self.solution,
            user="prover",
        )
        self.assertEqual(result.returncode, 0, result.stdout[-1500:] + result.stderr)
        self.assertIn("SANY-STATUS: valid", result.stdout)
        self.assertIn("PASS — 2/2", result.stdout)

    def test_agent_check_session_requires_unchanged_input(self):
        result = self.run_image(
            """cat > AddTwo.tla
            for attempt in 1 2; do
                check_proof_bin AddTwo.tla --mode proof-from-scratch --check-session session
            done
            echo >> AddTwo.tla
            if check_proof_bin AddTwo.tla --mode proof-from-scratch --check-session session; then
                exit 1
            fi""",
            self.solution,
            user="prover",
        )
        self.assertEqual(result.returncode, 0, result.stdout[-1500:] + result.stderr)
        self.assertEqual(result.stdout.count("PASS — 2/2"), 2)
        self.assertIn("cannot resume check", result.stdout + result.stderr)
