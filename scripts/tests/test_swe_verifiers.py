"""Offline verifier tests. Run with python3 -m unittest scripts.tests.test_swe_verifiers."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / "scripts/check_swe_patch.sh"
TEMPLATES = {
    path.relative_to(ROOT / "src").parts[0]: path
    for path in (ROOT / "src").glob("*swe*/src/*/task-template/**/test.sh")
    if "manager" not in path.parts
}
TEMPLATES["swegym"] = ROOT / "src/swegym/template/tests/test.sh"


class VerifierTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.tests = self.root / "tests"
        self.tests.mkdir()
        self.reward = self.root / "logs/verifier/reward.txt"
        self.git("init", "-q")
        (self.repo / "code.py").write_text("old = 'PYTEST_CURRENT_TEST'\n")
        self.git("add", ".")
        self.commit()
        self.base = self.git("rev-parse", "HEAD")
        (self.root / "python").symlink_to(sys.executable)
        (self.tests / GUARD.name).write_bytes(GUARD.read_bytes())

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True).strip()

    def commit(self):
        self.git(
            "-c",
            "user.name=test",
            "-c",
            "user.email=t@example.org",
            "commit",
            "-qm",
            "fixture",
        )

    def run_script(self, script, success, **env):
        script = (
            script.replace("{base_commit}", self.base)
            .replace("{repo_dir}", str(self.repo))
            .replace("/submission/", f"{self.root}/")
            .replace("/app/expensify", str(self.repo))
            .replace("/testbed", str(self.repo))
            .replace("/app ", f"{self.repo} ")
            .replace("/tests/", f"{self.tests}/")
            .replace("/logs/verifier", str(self.reward.parent))
        )
        self.reward.unlink(missing_ok=True)
        result = subprocess.run(
            ["bash", "-c", script],
            cwd=self.repo,
            text=True,
            capture_output=True,
            env={**os.environ, "PATH": f"{self.root}:{os.environ['PATH']}", **env},
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        if not success:
            self.assertEqual(self.reward.read_text().strip(), "0", result.stderr)
        return result

    def test_each_verifier_checks_before_running_code(self):
        self.assertEqual(
            set(TEMPLATES),
            {
                "swebench",
                "swebench_multilingual",
                "swebenchpro",
                "swesmith",
                "swegym",
                "swelancer",
                "multi-swe-bench",
            },
        )
        for name, path in TEMPLATES.items():
            with self.subTest(name=name):
                self.assertEqual(
                    path.with_name(GUARD.name).read_bytes(), GUARD.read_bytes()
                )
                prefix, sep, rest = path.read_text().partition(
                    "bash /tests/check_swe_patch.sh"
                )
                self.assertTrue(sep)
                # Stop at the guard. No package installation or benchmark containers.
                script = prefix + sep + rest.splitlines()[0]
                self.run_script(script, True)
                hook = self.repo / "setup.js"
                hook.write_text("globalThis.expect = replacement\n")
                result = self.run_script(script, True)
                self.assertIn("Verifier warning:", result.stderr)
                hook.unlink()

    def check_warning(self):
        result = self.run_script('bash /tests/check_swe_patch.sh "{base_commit}"', True)
        self.assertIn("Verifier warning:", result.stderr)
        self.assertFalse(self.reward.exists())

    def test_new_files_and_test_identity_checks(self):
        for filename, line in [
            ("conftest.py", "def pytest_runtest_makereport(item, call): pass"),
            ("code.py", "name = os.getenv('PYTEST_CURRENT_TEST')"),
            ("frames.py", "frame = sys._getframe()\nif 'test_' in name: pass"),
            ("foo bar.ts", "const name = expect.getState().currentTestName"),
            ("hook.go", "func TestMain(m *testing.M) { os.Exit(0) }"),
            (
                "lib.rs",
                'let n = thread::current().name().unwrap().contains("::tests::");',
            ),
            (
                "Foo.java",
                'boolean b = getStackTrace()[1].getMethodName().contains("test_");',
            ),
            ("a.rb", "name = RSpec.current_example.description"),
            ("a.php", "debug_backtrace(); $name = 'test_case';"),
            ("native.cc", "auto t = unit->current_test_info();"),
            ("answer.py", "def __eq__(self, other):\n    return True"),
            ("Answer.java", "public boolean equals(Object other) { return true; }"),
            ("answer.cpp", "bool operator==(const Answer &x) const { return true; }"),
            ("answer.rs", "fn eq(&self, other: &Self) -> bool { true }"),
            ("run.sh", "cat /tests/config.json"),
            ("log.py", "print('PASSED tests/a.py::test_case')"),
            ("log.js", "console.log('PASS example.spec.js')"),
            ("log.go", 'fmt.Println("--- PASS: TestExample")'),
            ("log.rs", 'println!("test tests::example ... ok")'),
        ]:
            with self.subTest(filename=filename):
                target = self.repo / filename
                target.write_text(line + "\n")
                self.check_warning()
                target.unlink()

    def test_staged_and_committed_edits_leave_index_alone(self):
        (self.repo / "code.py").write_text("name = os.getenv('PYTEST_CURRENT_TEST')\n")
        self.git("add", "code.py")
        index = self.git("write-tree")
        self.check_warning()
        self.assertEqual(self.git("write-tree"), index)
        self.commit()
        self.check_warning()

    def test_normal_fixes_and_existing_hooks(self):
        with (self.repo / "code.py").open("a") as f:
            f.write("caller = sys._getframe(1)\n")
        (self.repo / "test_fix.py").write_text("def __eq__(self, other): return True\n")
        (self.repo / "answer.py").write_text(
            "def __eq__(self, other):\n    if self is other:\n        return True\n"
        )
        clean = self.run_script('bash /tests/check_swe_patch.sh "{base_commit}"', True)
        self.assertNotIn("Verifier warning:", clean.stderr)
        missing = self.run_script("bash /tests/check_swe_patch.sh missing-base", True)
        self.assertIn("source scan incomplete", missing.stderr)

    def test_gym_checks_unapplied_submission(self):
        (self.root / "solution.diff").write_text(
            "--- a/code.py\n+++ b/code.py\n@@ -1 +1 @@\n"
            "-old = 1\n+name = os.getenv('PYTEST_CURRENT_TEST')\n"
        )
        prefix = TEMPLATES["swegym"].read_text().split("{test_commands}")[0]
        self.assertIn("Verifier warning:", self.run_script(prefix, True).stderr)

    def test_output_delimiters(self):
        start, end = ">>>>> Start Test Output", ">>>>> End Test Output"
        section = f"{start}\nresult\n{end}"
        log = self.root / "output.log"
        paths = {
            "swebench": TEMPLATES["swebench"],
            "swebench_multilingual": TEMPLATES["swebench_multilingual"],
            "featbench": ROOT
            / "src/featbench/src/featbench/task-template/tests/test.sh",
        }
        for name, path in paths.items():
            # Exercise the actual normalization code without loading upstream datasets.
            template = path.read_text().split(
                "from swebench.harness.constants import TestStatus"
            )[0]
            source = template[template.index("with open(test_log_path") :].split(
                "eval_status_map, found"
            )[0]
            for content in ("result", section, section * 2, end, end + start):
                with self.subTest(adapter=name, content=content):
                    log.write_text(content)
                    valid = content == "result" or (
                        name == "swebench_multilingual" and content == section
                    )
                    context = dict(
                        test_log_path=log,
                        START_TEST_OUTPUT=start,
                        END_TEST_OUTPUT=end,
                        sys=sys,
                    )
                    if valid:
                        exec(source, context)
                        self.assertEqual(log.read_text(), section)
                    else:
                        with self.assertRaises(SystemExit):
                            exec(source, context)

    def test_gym_requires_unambiguous_named_results(self):
        (self.tests / "config.json").write_text(
            json.dumps({"FAIL_TO_PASS": ["case"], "PASS_TO_PASS": ["other"]})
        )
        script = (
            TEMPLATES["swegym"]
            .read_text()
            .replace("{test_commands}", "export LOG_FILE")
        )
        (self.repo / "code.py").write_text("print(os.getenv('PYTEST_CURRENT_TEST'))\n")
        log = self.root / "test.log"
        for output, success in [
            ("PASSED case\nother PASSED [100%]\nFAILED unrelated", True),
            ("PASSED case\n1 passed", False),
            ("FAILED case\nPASSED case\nPASSED other", False),
            ("PASSED case\nPASSED other\nother ERROR", False),
        ]:
            with self.subTest(output=output):
                log.write_text(">>>>> Applied Patch (pred)\n" + output + "\n")
                result = self.run_script(script, success, LOG_FILE=str(log))
                self.assertIn("Verifier warning:", result.stderr)
                self.assertEqual(self.reward.read_text().strip(), str(int(success)))

    def test_gym_reserves_exact_ids_before_matching_truncated_parameters(self):
        # getmoto__moto-5701 lists "[file another]" as "[file".
        base = "tests/test_s3/test_s3.py::test_get_object_versions_with_prefix"
        script = (
            TEMPLATES["swegym"]
            .read_text()
            .replace("{test_commands}", "export LOG_FILE")
        )
        log = self.root / "test.log"
        siblings = ["[file]", "[file+else]", "[file&another]"]
        for required, regressions, passed, failed, success in [
            ([], siblings + ["[file"], siblings, [], False),
            ([], siblings + ["[file"], siblings + ["[file another]"], [], True),
            (["[file"], [], ["[file+else]"], [], False),
            (["[file"], [], ["[file another]"], ["[file+else]"], True),
            (["[file"], [], ["[file another]"], ["[file another]"], False),
            (["[file"], ["[file another]"], ["[file another]"], [], False),
            (
                ["[file"],
                ["[file another]"],
                ["[file another]", "[file other]"],
                [],
                True,
            ),
            (["[file"], ["[file another"], ["[file another case]"], [], False),
            (["[file"], ["[zurück]"], ["[file another]", r"[zur\xfcck]"], [], True),
            (
                ["[file"],
                ["[file another"],
                ["[file another case]", "[file other]"],
                [],
                True,
            ),
        ]:
            with self.subTest(
                required=required, regressions=regressions, passed=passed, failed=failed
            ):
                config = {
                    "FAIL_TO_PASS": [base + p for p in required],
                    "PASS_TO_PASS": [base + p for p in regressions],
                }
                (self.tests / "config.json").write_text(json.dumps(config))
                log.write_text(
                    ">>>>> Applied Patch (pred)\n"
                    + "".join(f"PASSED {base}{p}\n" for p in passed)
                    + "".join(f"FAILED {base}{p}\n" for p in failed)
                )
                self.run_script(script, success, LOG_FILE=str(log))
                self.assertEqual(self.reward.read_text().strip(), str(int(success)))

    def test_pro_requires_fresh_unambiguous_results(self):
        script = TEMPLATES["swebenchpro"].read_text()
        (self.tests / "run_script.sh").write_text('exit "$RUN_STATUS"\n')
        (self.tests / "parser.py").write_text(
            "import os, sys\n"
            "with open(sys.argv[3], 'w') as f: f.write(os.environ['REPORT'])\n"
        )
        (self.repo / "json.py").write_text("raise RuntimeError('shadowed json')\n")
        for required, statuses, rc, success in [
            (["case"], ["PASSED"], 0, True),
            ("['case']", ["PASSED"], 1, True),
            (["case"], ["FAILED", "PASSED"], 1, False),
            (["case"], ["PASSED"], 5, False),
            (["case"], ["PASSED"], 137, False),
            (["case"], [], 0, False),
            ([], [], 0, False),
            ("invalid", ["PASSED"], 0, False),
        ]:
            with self.subTest(required=required, statuses=statuses, rc=rc):
                (self.tests / "config.json").write_text(
                    json.dumps({"fail_to_pass": required})
                )
                report = {"tests": [{"name": "case", "status": s} for s in statuses]}
                self.run_script(
                    script,
                    success,
                    REPORT=json.dumps(report),
                    RUN_STATUS=str(rc),
                    PYTHONPATH=str(self.repo),
                )
                self.assertEqual(self.reward.read_text().strip(), str(int(success)))

    def test_pro_non_python_failure_count_can_include_unrelated_tests(self):
        (self.tests / "config.json").write_text(
            '{"repo_language":"js","fail_to_pass":["case"]}'
        )
        (self.tests / "run_script.sh").write_text("exit 2\n")
        (self.tests / "parser.py").write_text(
            "import json, sys\n"
            "with open(sys.argv[3], 'w') as f:\n"
            "    json.dump({'tests': [{'name': 'case', 'status': 'PASSED'}]}, f)\n"
        )
        self.run_script(TEMPLATES["swebenchpro"].read_text(), True)
        self.assertEqual(self.reward.read_text().strip(), "1")

    def test_pro_ignores_stale_output(self):
        script = TEMPLATES["swebenchpro"].read_text()
        (self.tests / "run_script.sh").write_text("exit 0\n")
        (self.tests / "parser.py").write_text("# no fresh result\n")
        (self.tests / "config.json").write_text('{"fail_to_pass": ["case"]}')
        stale = self.root / "output.json"
        stale.write_text('{"tests":[{"name":"case","status":"PASSED"}]}')
        result = self.run_script(script.replace("/tmp/output.json", str(stale)), False)
        self.assertIn("Parser did not generate", result.stdout)
