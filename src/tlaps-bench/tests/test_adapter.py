"""Fast unit tests plus checks against a local pinned checkout when provided."""

import hashlib
import io
import json
import os
import subprocess
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tlaps_bench.adapter import (
    ARCHIVE_SHA256,
    ARCHIVE_URL,
    PACKAGE,
    REVISION,
    TEMPLATE,
    Module,
    TLAPSBenchAdapter,
    download,
    select,
)
from tlaps_bench.main import default_output_dir, main
from tlaps_bench.metric import aggregate, job_records

REPO = os.environ.get("TLAPS_BENCH_REPO")


def module(spec_id, split="current", solution=None):
    return Module(spec_id, split, [], {}, "", solution, None, solution is not None)


class AdapterTests(unittest.TestCase):
    def test_splits_default_to_distinct_output_directories(self):
        self.assertEqual(default_output_dir(None), default_output_dir("current"))
        self.assertEqual(default_output_dir(None).name, "tlaps-bench")
        self.assertEqual(default_output_dir("verified").name, "tlaps-bench-verified")
        self.assertEqual(default_output_dir("parity").name, "tlaps-bench-parity")
        with (
            patch("sys.argv", ["tlaps-bench", "--task-ids", "Cantor/Cantor1.tla"]),
            patch("tlaps_bench.main.TLAPSBenchAdapter") as adapter,
        ):
            main()
            self.assertEqual(
                adapter.call_args.kwargs["output_dir"].name, "tlaps-bench-selected"
            )

    def test_toolchain_and_corpus_are_pinned_together(self):
        dockerfile = (TEMPLATE / "environment/Dockerfile").read_text()
        self.assertIn(ARCHIVE_URL, dockerfile)
        self.assertIn(f"--checksum=sha256:{ARCHIVE_SHA256}", dockerfile)
        self.assertIn(REVISION, ARCHIVE_URL)

    def test_download_checksum(self):
        with (
            patch("urllib.request.urlopen", return_value=io.BytesIO(b"altered")),
            self.assertRaisesRegex(ValueError, "Checksum"),
        ):
            download("https://example.invalid/bench", ARCHIVE_SHA256)

    def test_reference_checks_both_module_and_source(self):
        m = module("a/b.tla")
        m.bundle = "a" * 64
        bundle = dict(
            specId=m.spec_id,
            source="proof",
            sourceSha256=hashlib.sha256(b"proof").hexdigest(),
        )
        with patch("tlaps_bench.adapter.download") as fetch:
            fetch.return_value = json.dumps(bundle).encode()
            self.assertEqual(m.reference(), "proof")
            for invalid in (dict(specId="other"), dict(source="edited")):
                fetch.return_value = json.dumps(bundle | invalid).encode()
                with self.assertRaisesRegex(ValueError, "Mismatched"):
                    m.reference()

    def test_public_proof_refinements_are_confined_to_helper_steps(self):
        m = module("a/b.tla")
        m.bundle = "a" * 64
        source = "LEMMA Help == TRUE\n  BY ONLY Fact\nTHEOREM Goal == TRUE\nBY Help\n"
        bundle = dict(
            specId=m.spec_id,
            source=source,
            sourceSha256=hashlib.sha256(source.encode()).hexdigest(),
            units={
                "helper:Help": dict(kind="helper", proofLines=[2]),
                "goal": dict(kind="target", proofLines=[4]),
            },
        )
        with patch("tlaps_bench.adapter.download", return_value=json.dumps(bundle)):
            m.helper_steps = {"2": "Isa"}
            self.assertEqual(m.reference(), source.replace("ONLY ", "ONLY Isa, "))
            for number in ("1", "3", "4"):
                m.helper_steps = {number: "Isa"}
                with self.assertRaisesRegex(ValueError, "helper proof"):
                    m.reference()
            m.solution = source
            self.assertEqual(m.reference(), source)

    def test_selection(self):
        first = module("group/a.tla")
        other = module("Archive/b.tla", split="retired", solution="ok")
        modules = [first, other]
        self.assertEqual(select(modules, "current", None), [first])
        first.solution = "external attempt"
        self.assertEqual(select(modules, "verified", None), [other])
        for key in [other.spec_id, other.slug, f"specular-org/{other.slug}"]:
            self.assertEqual(select(modules, "all", [key, key]), [other])
        with self.assertRaisesRegex(ValueError, "Unknown"):
            select(modules, "current", [other.spec_id])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            select([first, module("GROUP/A.tla")], "all", None)

    def test_bad_arguments_fail_before_network_access(self):
        for options in [
            dict(limit=0),
            dict(check_timeout=-1),
            dict(no_oracles=True, require_oracles=True),
        ]:
            with self.assertRaises(ValueError):
                TLAPSBenchAdapter(Path("unused"), **options).run()

    def test_weighted_coverage_and_excluded_trials(self):
        results = [
            dict(reward=1, trusted_proof_units=1, proof_units=1),
            dict(reward=0.5, trusted_proof_units=1, proof_units=2),
            None,
            {"reward": 0},
        ]
        self.assertEqual(
            aggregate(results),
            dict(
                proof_unit_score=2 / 3,
                module_pass_rate=0.5,
                trusted_proof_units=2,
                proof_units=3,
                scored_modules=2,
                excluded_modules=2,
            ),
        )
        for bad in (
            dict(reward=1, trusted_proof_units=1, proof_units=2),
            dict(reward=0.5, trusted_proof_units=0.5, proof_units=1),
            dict(reward=1, trusted_proof_units=1, proof_units=1, module_complete=0),
        ):
            with self.subTest(record=bad), self.assertRaises(ValueError):
                aggregate([bad])
        self.assertNotIn("proof_unit_score", aggregate([None]))

    def test_job_metric_does_not_mix_repetitions_or_score_missing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary = root / "result.json"
            summary.write_text(json.dumps(dict(finished_at=None, n_total_trials=2)))
            with self.assertRaisesRegex(ValueError, "finished job"):
                job_records(root)
            summary.write_text(json.dumps(dict(finished_at="done", n_total_trials=2)))
            trial = {"task_name": "first", "verifier_result": None}
            (root / "a").mkdir()
            (root / "a/result.json").write_text(json.dumps(trial))
            with self.assertRaisesRegex(ValueError, "one result"):
                job_records(root)
            (root / "b").mkdir()
            second = root / "b/result.json"
            second.write_text(json.dumps(trial))
            with self.assertRaisesRegex(ValueError, "one trial"):
                job_records(root)
            second.write_text(json.dumps(dict(trial, task_name="second")))
            self.assertEqual(job_records(root), [None, None])
            (root / "result.json").write_text(
                json.dumps(
                    dict(finished_at="done", n_total_trials=2, stats={"n_retries": 1})
                )
            )
            with self.assertRaisesRegex(ValueError, "without retries"):
                job_records(root)

    def test_job_metric_observes_harbor_reward_validity_and_agent_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "result.json").write_text(
                json.dumps(dict(finished_at="done", n_total_trials=2))
            )
            rewards = dict(reward=1, trusted_proof_units=1, proof_units=1)
            for name in ("first", "second"):
                (root / name).mkdir()
                trial = dict(
                    task_name=name,
                    agent_info=dict(name="oracle"),
                    verifier_result=dict(rewards=rewards),
                    reward_valid=name == "first",
                )
                path = root / name / "result.json"
                path.write_text(json.dumps(trial))
            result = aggregate(job_records(root))
            self.assertEqual(result["excluded_modules"], 1)
            self.assertEqual(result["proof_units"], 1)
            trial["agent_info"]["name"] = "nop"
            path.write_text(json.dumps(trial))
            with self.assertRaisesRegex(ValueError, "single agent"):
                job_records(root)


@unittest.skipUnless(REPO, "Set TLAPS_BENCH_REPO to a TLAPS-Bench checkout")
class CorpusTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.out = self.tmp / "data"

    def generate(self, **kwargs):
        buf = io.StringIO()
        with redirect_stdout(buf):
            TLAPSBenchAdapter(self.out, repo_path=Path(REPO), **kwargs).run()
        return buf.getvalue()

    def test_parity_patch_applies_to_pinned_launcher_only(self):
        install = "docker/install-scripts/install-codex.sh"
        backend = "src/evaluator/backends/codex.py"
        for filename in (install, backend):
            target = self.tmp / filename
            target.parent.mkdir(parents=True)
            target.write_bytes(
                subprocess.check_output(
                    ["git", "-C", REPO, "show", f"{REVISION}:{filename}"]
                )
            )
        patchfile = PACKAGE.parents[1] / "codex-parity.patch"
        subprocess.run(["git", "apply", patchfile], cwd=self.tmp, check=True)
        self.assertIn("@openai/codex@0.180.0 ", (self.tmp / install).read_text())
        self.assertIn("unified_exec", (self.tmp / backend).read_text())
        self.assertEqual(
            {
                p.relative_to(self.tmp).as_posix()
                for p in self.tmp.rglob("*")
                if p.is_file()
            },
            {install, backend},
        )

    def test_exact_inputs_and_policy_for_every_module(self):
        self.generate(split="all", no_oracles=True)
        configs = list(self.out.glob("*/task.toml"))
        self.assertEqual(len(configs), 125)

        def upstream(path):
            return subprocess.check_output(
                ["git", "-C", REPO, "show", f"{REVISION}:{path}"]
            )

        base = "benchmark/proof-from-scratch-module"
        manifest = json.loads(upstream(f"{base}/manifest.json"))["module_tasks"]
        entries = {e["spec"]["task_id"]: e for e in manifest}
        prompt = upstream("src/evaluator/prompts/proof-from-scratch.txt").decode()
        counts = {"current": [0, 0], "next": [0, 0], "retired": [0, 0]}
        seen = set()
        for config in configs:
            task = config.parent
            parsed = tomllib.loads(config.read_text())
            meta = parsed["metadata"]
            spec = meta["spec_id"]
            self.assertNotIn(spec, seen)
            seen.add(spec)
            entry = entries[spec]
            target = Path(spec).name
            ids = [u["task_id"] for u in entry["spec"]["proof_units"]]
            counts[meta["split"]][0] += 1
            counts[meta["split"]][1] += len(ids)
            self.assertEqual(meta["source_revision"], REVISION)
            self.assertEqual(meta["proof_unit_ids"], ids)
            self.assertEqual(parsed["task"]["name"], f"specular-org/{task.name}")
            self.assertRegex(task.name, r"^[a-z0-9-]{1,63}$")
            self.assertEqual(len(parsed["task"]["authors"]), 16)
            self.assertEqual(parsed["artifacts"], [f"/workspace/{target}"])
            self.assertEqual(parsed["verifier"]["environment_mode"], "separate")
            self.assertEqual(parsed["agent"]["network_mode"], "no-network")
            self.assertEqual(meta["base_check_timeout_sec"], 600)
            self.assertEqual(
                meta["effective_check_timeout_sec"], 150 * min(len(ids) + 3, 12)
            )
            self.assertEqual(
                parsed["verifier"]["timeout_sec"], 150 * min(len(ids) + 3, 12) + 60
            )
            self.assertEqual(
                (task / "instruction.md").read_text(),
                prompt.format(
                    benchmark_basename=target,
                    tlapm_path="/opt/tlapm",
                    tlapm_lib="/opt/proof-libraries/tlapm",
                ),
            )
            inputs = task / "environment/task"
            self.assertTrue((inputs.parent / "NOTICE").is_file())
            self.assertTrue((inputs.parent / "LICENSE").is_file())
            self.assertTrue((inputs.parent / "LICENSES").is_dir())
            self.assertEqual(
                (task / "tests/Dockerfile").read_text(),
                (inputs.parent / "Dockerfile").read_text()
                + "\nCOPY test.sh verify.py /tests/\n",
            )
            names = [spec, *entry["context"]]
            self.assertEqual(
                {p.name for p in inputs.iterdir()}, {Path(p).name for p in names}
            )
            for item in names:
                source = (inputs / Path(item).name).read_bytes()
                self.assertEqual(source, upstream(f"{base}/{item}"))
                self.assertEqual(
                    (task / "tests/task" / Path(item).name).read_bytes(), source
                )
            self.assertFalse((task / "solution").exists())
        self.assertEqual(
            counts, {"current": [9, 57], "next": [2, 13], "retired": [114, 245]}
        )

    def test_list_default_and_parity(self):
        rows = self.generate(list_only=True).splitlines()
        self.assertEqual(len(rows), 9)
        self.assertEqual(sum(int(r.split("\t")[3]) for r in rows), 57)
        parity = self.generate(list_only=True, split="parity").splitlines()
        self.assertEqual(
            sorted(int(r.split("\t")[3]) for r in parity), [1, 2, 5, 6, 9, 15]
        )
        self.assertFalse(self.out.exists())

    def test_nondefault_budget_is_frozen_at_generation(self):
        self.generate(
            task_ids=["tlaplus_examples_LearnProofs/AddTwo.tla"],
            check_timeout=17,
        )
        task = next(self.out.iterdir())
        config = tomllib.loads((task / "task.toml").read_text())
        self.assertEqual(config["metadata"]["base_check_timeout_sec"], 17)
        self.assertEqual(config["metadata"]["effective_check_timeout_sec"], 22)
        self.assertEqual(config["verifier"]["timeout_sec"], 82)
        for path in ("environment/Dockerfile", "tests/Dockerfile"):
            dockerfile = (task / path).read_text()
            self.assertIn("TLAPS_CHECK_TIMEOUT=22", dockerfile)
            self.assertIn('"effective_timeout_secs":22', dockerfile)

    def test_oracles_are_separate_and_overwrite_is_explicit(self):
        options = dict(task_ids=["Cantor/Cantor1.tla"], require_oracles=True)
        self.generate(**options)
        task = next(self.out.iterdir())
        solution = (task / "solution/solution.tla").read_text()
        blank = (task / "environment/task/Cantor1.tla").read_text()
        self.assertIn("PROOF OMITTED", blank)
        self.assertNotIn("PROOF OMITTED", solution)
        self.assertNotIn(solution, (task / "instruction.md").read_text())
        marker = task / "marker"
        marker.touch()
        self.generate(**options)
        self.assertTrue(marker.exists())
        self.generate(overwrite=True, **options)
        self.assertFalse(marker.exists())
        self.assertEqual((task / "solution/solution.tla").read_text(), solution)
        with self.assertRaisesRegex(ValueError, "No reference"):
            self.generate(split="next", require_oracles=True)

    def test_local_solution_rejects_edits_to_fixed_text(self):
        path = self.tmp / "oracles/Cantor/Cantor1/agent/solution.tla"
        path.parent.mkdir(parents=True)
        self.generate(task_ids=["Cantor/Cantor1.tla"])
        solution = next(self.out.glob("*/solution/solution.tla")).read_text()
        path.write_text(solution.replace("THEOREM cantor", "THEOREM altered"))
        with self.assertRaisesRegex(ValueError, "Reference changed fixed text"):
            self.generate(
                oracle_dir=self.tmp / "oracles",
                task_ids=["Cantor/Cantor1.tla"],
                overwrite=True,
            )
        self.assertEqual(
            next(self.out.glob("*/solution/solution.tla")).read_text(), solution
        )

    def test_only_selected_local_solutions_are_read(self):
        path = self.tmp / "oracles/Cantor/Cantor5.tla"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"\xffinvalid candidate")
        options = dict(oracle_dir=self.tmp / "oracles", require_oracles=True)
        self.generate(task_ids=["Cantor/Cantor1.tla"], **options)
        self.assertEqual(len(list(self.out.glob("*/solution/solution.tla"))), 1)
        with self.assertRaises(ValueError):
            self.generate(task_ids=["Cantor/Cantor5.tla"], **options)

    def test_overwrite_checks_ownership_and_oracle_availability(self):
        options = dict(task_ids=["Cantor/Cantor1.tla"])
        self.generate(no_oracles=True, **options)
        task = next(self.out.iterdir())
        with self.assertRaisesRegex(ValueError, "Existing task has no oracle"):
            self.generate(require_oracles=True, **options)
        (task / "task.toml").write_text('[task]\nname = "someone/else"\n')
        with self.assertRaisesRegex(ValueError, "unrelated task"):
            self.generate(overwrite=True, **options)
        self.assertIn("someone/else", (task / "task.toml").read_text())

    def test_failed_generation_preserves_existing_selection(self):
        options = dict(task_ids=["Cantor/Cantor1.tla", "Cantor/Cantor5.tla"])
        self.generate(no_oracles=True, **options)
        tasks = sorted(self.out.iterdir())
        for task in tasks:
            (task / "keep").touch()
        with (
            patch.object(Module, "reference", side_effect=["ok", OSError("offline")]),
            self.assertRaisesRegex(OSError, "offline"),
        ):
            self.generate(overwrite=True, **options)
        self.assertEqual(tasks, sorted(self.out.iterdir()))
        for task in tasks:
            self.assertTrue((task / "keep").is_file())
            self.assertFalse((task / "solution").exists())

    def test_overwrite_refuses_a_symlink(self):
        self.out.mkdir()
        link = self.out / module("Cantor/Cantor1.tla").slug
        link.symlink_to(self.tmp, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.generate(task_ids=["Cantor/Cantor1.tla"], overwrite=True)
        self.assertTrue(link.is_symlink())

    def test_supplied_reference_catalog(self):
        refs = json.loads((PACKAGE / "references.json").read_bytes())
        rows = self.generate(split="verified", list_only=True).splitlines()
        self.assertEqual(len(rows), 75)
        self.assertEqual({row.split("\t")[1] for row in rows}, refs.keys())
        self.assertEqual(sum(int(row.split("\t")[3]) for row in rows), 138)
        ids = [name for name, ref in refs.items() if "proofs" in ref]
        self.assertEqual(len(ids), 67)
        self.generate(task_ids=ids, require_oracles=True)
        self.assertEqual(len(list(self.out.glob("*/solution/solution.tla"))), len(ids))
