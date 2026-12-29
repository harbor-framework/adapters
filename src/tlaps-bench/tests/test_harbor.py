"""Opt-in end-to-end comparison with the pinned TLAPS-Bench CLI, without inference."""

import json
import os
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from tlaps_bench.adapter import TLAPSBenchAdapter
from tlaps_bench.metric import aggregate, job_records

REPO = os.getenv("TLAPS_BENCH_REPO")
ROOT = Path(__file__).resolve().parents[3]


@unittest.skipUnless(
    REPO and os.environ.get("TLAPS_TEST_HARBOR") == "1",
    "Set TLAPS_BENCH_REPO and TLAPS_TEST_HARBOR=1",
)
class HarborTests(unittest.TestCase):
    def test_artifact_transfer_and_proof_unit_metric(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name)
        tasks = work / "tasks"
        TLAPSBenchAdapter(
            tasks,
            repo_path=Path(REPO),
            task_ids=["Cantor/Cantor1.tla", "tlaplus_examples_LearnProofs/AddTwo.tla"],
            require_oracles=True,
        ).run()

        # Make a real, partial submission. Leave both target statements intact.
        solution = next(tasks.glob("*-addtwo/solution/solution.tla"))
        source = solution.read_text()
        start = source.index("\n", source.index("AddTwo_Even.tla"))
        end = source.index(r"\* END AGENT PROOF", start)
        solution.write_text(source[:start] + "\nPROOF OMITTED\n" + source[end:])

        job = work / "jobs" / "partial"
        subprocess.run(
            [
                "harbor",
                "run",
                "-c",
                "src/tlaps-bench/run_tlaps-bench.yaml",
                "-p",
                tasks,
                "-o",
                job.parent,
                "--job-name",
                job.name,
            ],
            cwd=ROOT,
            check=True,
        )
        expected = dict(
            proof_unit_score=2 / 3,
            module_pass_rate=0.5,
            trusted_proof_units=2,
            proof_units=3,
            scored_modules=2,
            excluded_modules=0,
        )
        self.assertEqual(aggregate(job_records(job)), expected)
        stats = json.loads((job / "result.json").read_bytes())["stats"]
        self.assertEqual(stats["n_errored_trials"], 0)
        (evaluation,) = stats["evals"].values()
        self.assertEqual(evaluation["metrics"], [expected])
        for path in job.glob("*/result.json"):
            name = json.loads(path.read_bytes())["task_name"].split("/")[-1]
            task = tasks / name
            metadata = tomllib.loads((task / "task.toml").read_text())["metadata"]
            submitted = (
                path.parent / "artifacts/workspace" / Path(metadata["spec_id"]).name
            )
            self.assertEqual(
                submitted.read_bytes(), (task / "solution/solution.tla").read_bytes()
            )

        # Replay the submitted bytes, independent of the solution directories.
        command = [
            "uv",
            "run",
            "--project",
            Path(REPO).resolve(),
            "--frozen",
            "python",
            Path(__file__).with_name("replay_upstream.py").resolve(),
            "--tasks",
            tasks,
            "--job-dir",
            job,
            "--output-dir",
            work / "replay",
        ]
        upstream_env = os.environ.copy()
        upstream_env.pop("VIRTUAL_ENV", None)
        subprocess.run(command, cwd=ROOT, env=upstream_env, check=True)

        # Disagreements among the raw checker output, saved module reports,
        # numeric rewards and job results must be caught before replay.
        for name, value, message in (
            ("reward.json", "{}", "inconsistent Harbor reward"),
            ("reward.txt", "0", "Text reward differs"),
            ("module_result.json", "{}", "Stored module result differs"),
            ("check.result", "", "Expected exactly one module result"),
        ):
            with self.subTest(file=name):
                evidence = next(job.glob(f"*/verifier/{name}"))
                original = evidence.read_bytes()
                evidence.write_text(value)
                failed = subprocess.run(
                    command, cwd=ROOT, env=upstream_env, text=True, capture_output=True
                )
                evidence.write_bytes(original)
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn(message, failed.stderr)
