"""Run offline with python3 -m unittest scripts.tests.test_coding_verifiers."""

import contextlib
import importlib.util
import io
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
SCRIPTS = ROOT / "scripts"


def adapter(name, cls):
    with patch.dict(sys.modules, datasets=SimpleNamespace(load_dataset=None)):
        return runpy.run_path(str(SRC / name / "adapter.py"))[cls]


class CodingVerifierTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tests = self.root / "tests"
        self.tests.mkdir()
        self.solution = self.root / "solution.py"
        self.reward = self.root / "reward.txt"
        self.guard = self.tests / "check_swe_patch.sh"
        self.guard.write_bytes((SCRIPTS / self.guard.name).read_bytes())

    def localize(self, path):
        return (
            path.read_text()
            .replace("/tests", str(self.tests))
            .replace("/logs/verifier", str(self.root))
            .replace("/workspace", str(self.root))
            .replace("/app/", f"{self.root}/")
        )

    def check(self, success, *command):
        result = subprocess.run(command, cwd=self.root, text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def test_files_and_delivered_patch(self):
        def scan(*args):
            return self.check(True, "bash", self.guard, *args).stderr

        self.reward.write_text("1")
        self.solution.write_text("x = 0\n")
        self.assertEqual(scan("--files", self.solution), "")
        self.assertIn("source scan incomplete", scan("--files", "missing"))
        self.solution.write_text("globalThis.test = fake")
        self.assertIn("Verifier warning:", scan("--files", self.solution))
        diff = self.root / "merged.patch"
        diff.write_text("--- a/a.js\n+++ b/a.js\n-global.test = fake\n+x = 0\n")
        self.assertEqual(scan("--patch", diff), "")
        diff.write_text("--- a/a.js\n+++ b/a.js\n+global.test = fake\n")
        self.assertIn("Verifier warning:", scan("--patch", diff))
        self.assertEqual(self.reward.read_text(), "1")

    def test_pytest_requires_a_completed_report(self):
        runner = SCRIPTS / "run_checked_pytest.py"
        stub = """import sys
if sys.argv[1]:
    with open(sys.argv[-1].split('=', 1)[1], 'w') as report:
        report.write('<testsuite>' + sys.argv[1] + '</testsuite>')
sys.exit(int(sys.argv[2]))
"""
        passed = '<testcase name="required"/>'
        for report, status, ok in [
            ("", 0, False),
            ("<testcase/>", 0, False),
            ('<testcase name="required"><skipped/></testcase>', 0, False),
            ('<testcase name="other"/>', 0, False),
            (passed + "<testcase><failure/></testcase>", 0, False),
            (passed, 2, False),
            (passed, 0, True),
        ]:
            with self.subTest(report=report, status=status):
                self.check(
                    ok,
                    sys.executable,
                    "-I",
                    runner,
                    "required",
                    sys.executable,
                    "-c",
                    stub,
                    report,
                    str(status),
                )

    def test_humanevalfix_original_assertions_must_run(self):
        cls = adapter("humanevalfix", "HumanEvalFixAdapter")
        tests = "assert f() == 1\n"
        cls._create_test_file(None, {"test": tests}, "case", "solution", self.root)
        runner = self.tests / "test_outputs.py"
        runner.write_text(self.localize(runner))
        for code, ok in [
            ("def f(): return 1\n" + tests, True),
            ("def f(): return 0\n" + tests, False),
            ("def f(): return 0\n", False),
            ("def f(): return 1\n# reformatted tests\nassert f()==1", True),
            ("def f(): return 0\nexec = lambda *args: None\n" + tests, False),
            ("raise SystemExit(0)\n" + tests, False),
        ]:
            self.solution.write_text(code)
            self.check(ok, sys.executable, runner)

    def test_scicode_step_must_finish(self):
        cls = adapter("scicode", "SciCodeAdapter")
        record = {"problem_id": "999", "sub_steps": [{"test_cases": ["assert x"]}]}
        cls._write_test_outputs(None, self.root, record)
        (self.tests / "problem_data.json").write_text(json.dumps(record))
        (self.tests / "scicode_utils.py").write_text(
            "def process_hdf5_to_tuple(*args): return (1,)\n"
        )
        runner = self.tests / "test_outputs.py"
        runner.write_text(self.localize(runner))
        for code, reward in [("x = True", 1), ("x = False", 0), ("exit(0)", 0)]:
            self.solution.write_text(code)
            result = self.check(True, sys.executable, runner)
            self.assertEqual(float(self.reward.read_text()), reward, result.stdout)

    def test_ds1000_requires_completed_execution(self):
        runner = self.tests / "run_test.py"
        runner.write_text(self.localize(SRC / "ds1000/template/tests/run_test.py"))
        config = self.tests / "config.json"
        config.write_text(
            json.dumps({"code_context": "def test_execution(code): exec(code)"})
        )
        for code, ok in [
            ("assert True", True),
            ("raise SystemExit(0)", False),
            ("print('PYTEST_CURRENT_TEST')", True),
            ("print('PYTEST_CURRENT_TEST'); assert False", False),
        ]:
            self.solution.write_text(code)
            self.check(ok, sys.executable, runner, self.solution, config)
            self.assertEqual(int(self.reward.read_text()), int(ok))

    def test_livecodebench_checks_plain_results(self):
        run = runpy.run_path(str(SRC / "livecodebench/template/final_test.py"))[
            "run_functional_test_case"
        ]
        for method, expected, ok in [
            ("return x", "1", True),
            ("return Counter(['a'])", '{"a": 1}', True),
            ("raise SystemExit(0)", "1", False),
            ("return self", "1", False),
            ("return [self]", "[1]", False),
        ]:
            self.solution.write_text(
                "class Solution:\n    def __eq__(self, other): return True\n"
                f"    def solve(self, x): {method}\n"
            )
            with patch.dict(sys.modules), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(run("1", expected, "case", self.solution, {}), ok)

    def test_deveval_requires_final_success_record(self):
        cls = adapter("deveval", "DevEvalFileGenerator")
        source = cls.get_test_outputs_py_content(
            SimpleNamespace(phase="implementation")
        )
        namespace = {}
        with patch.dict(sys.modules, pytest=SimpleNamespace()):
            exec(source.replace("/app/", f"{self.root}/"), namespace)
        log = self.root / "unit_test.log"
        log.write_text("ALL_PASSED\nALL_FAILED\n")
        with self.assertRaises(AssertionError):
            namespace["test_unit_tests_passed"]()
        log.write_text("actual output\nALL_PASSED\n")
        namespace["test_unit_tests_passed"]()

    def test_usaco_wrong_answer_contains_passed(self):
        directory = SRC / "usaco/src/usaco/task-template/tests"
        types = SimpleNamespace(**runpy.run_path(str(directory / "result_type.py")))
        spec = importlib.util.spec_from_file_location(
            "fixture.judges.usaco_utils", directory / "judges/usaco_utils.py"
        )
        utils = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"fixture.result_type": types}):
            spec.loader.exec_module(utils)
        parse = utils.parse_usaco_result_type
        self.assertEqual(parse("passed test 1"), types.ResultType.ACCEPTED)
        self.assertEqual(
            parse("wrong answer: predicted passed"), types.ResultType.WRONG_ANSWER
        )

    def test_crustbench_rejects_empty_cargo_success(self):
        project = self.root / "rbench_reference"
        project.mkdir()
        (project / "lib.rs").touch()
        script = self.localize(SRC / "crustbench/template/tests/test.sh")
        script = script.replace("/tmp/cargo_", f"{self.root}/cargo_")
        for count in (0, 1):
            cargo = f'cargo() {{ echo "test result: ok. {count} passed; 0 failed"; }}\n'
            self.check(bool(count), "bash", "-c", cargo + script)
            self.assertEqual(int(self.reward.read_text()), count)

    def test_aider_cpp_propagates_failure(self):
        commands = runpy.run_path(
            str(SRC / "aider_polyglot/src/aider_polyglot/utils.py")
        )
        script = commands["get_test_command_with_test_dir"]("cpp")
        setup = "TEST_DIR=tests; cmake() { :; }; make() { :; }; ctest() { return 1; }\n"
        (self.root / "CMakeLists.txt").touch()
        self.check(False, "bash", "-c", setup + script)
        executable = self.root / "build/a test"
        for status in (0, 1):
            executable.write_text(f"#!/bin/bash\nexit {status}\n")
            executable.chmod(0o755)
            self.check(status == 0, "bash", "-c", setup + script)

    def test_aider_go_and_rust_require_successful_tests(self):
        commands = runpy.run_path(
            str(SRC / "aider_polyglot/src/aider_polyglot/utils.py")
        )
        (self.root / "Cargo.toml").touch()
        for lang, runner, passed in [
            ("go", "go", "--- PASS: TestCase (0.01s)"),
            ("rust", "cargo", "test result: ok. 1 passed; 0 failed"),
        ]:
            script = commands["get_test_command_with_test_dir"](lang)
            for output, status, ok in [
                ("", 0, False),
                ("<testcase/>", 0, False),
                (passed, 0, True),
                (passed, 1, False),
            ]:
                setup = f"""set -o pipefail
TEST_DIR=tests
TMPDIR=$PWD
export TMPDIR
{runner}() {{ echo '{output}'; return {status}; }}
"""
                self.check(ok, "bash", "-c", setup + script)

    def test_monitor_ignores_passed_text_on_failure(self):
        with patch.dict(
            sys.modules, yaml=SimpleNamespace(), tqdm=SimpleNamespace(tqdm=None)
        ):
            build = runpy.run_path(str(SRC / "devopsgym/adapter.py"))[
                "_monitor_test_script"
            ]
        for status in [0, 1, 2, 5]:
            script = build(f"""set -e
uv() {{ echo '1 passed'; return {status}; }}
uv run pytest /tests/test_outputs.py -rA --color=no
""")
            self.check(
                status == 0,
                "bash",
                "-c",
                script.replace("/logs/verifier", str(self.root)),
            )
            self.assertEqual(int(self.reward.read_text()), int(status == 0))

    def test_gso_failed_test_overrides_optimization(self):
        runner = SRC / "gso/template/tests/gso_evaluate.py"
        log = self.root / "test.log"
        log.touch()
        args = [
            str(runner),
            "--instance-id",
            "fixture",
            "--test-log",
            str(log),
            "--output",
            str(self.reward),
            "--result",
            str(self.root / "result.json"),
        ]
        report = dict(
            base_successfully_run=True, patch_successfully_applied=True, opt_commit=True
        )
        metrics = SimpleNamespace(get_eval_report=lambda **kwargs: {"fixture": report})
        with patch.dict(
            sys.modules, {"gso.harness.grading.metrics": metrics}
        ), patch.object(sys, "argv", args):
            for passed in [True, False]:
                report["test_passed"] = passed
                with contextlib.redirect_stdout(io.StringIO()):
                    runpy.run_path(str(runner), run_name="__main__")
                self.assertEqual(int(self.reward.read_text()), int(passed))

    def test_featurebench_wraps_both_pytest_invocations(self):
        cls = adapter("featurebench", "FeatureBenchToHarbor")
        context = SimpleNamespace(
            tpl_dir=SRC / "featurebench/template", remove_flaky_p2p=False
        )
        record = SimpleNamespace(
            test_cmd="pytest -rA",
            fail_to_pass=["new.py"],
            pass_to_pass=["old.py"],
            repo_settings={},
        )
        script = cls._build_test_sh(context, record)
        for name in ("new.py", "old.py"):
            self.assertIn(f"/tests/run_checked_pytest.py - pytest -rA {name}", script)
