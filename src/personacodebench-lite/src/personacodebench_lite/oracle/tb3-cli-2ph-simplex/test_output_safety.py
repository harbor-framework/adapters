"""Check that lp_solve replaces its reports only when a run succeeds."""

import json
import pickle
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENTRYPOINTS = (["lp_solve"], [sys.executable, "/app/lp_solve"])
REPORTS = (
    ("--output_file", "tableau.pkl"),
    ("--degeneracy_report_file", "degeneracy.pkl"),
    ("--problem_report_file", "problem.txt"),
    ("--basic_variables_file", "basis.pkl"),
)
LOG = ("--pivot_log_file", "pivots.jsonl")
TABLEAU = [[0.0, 1.0, 1.0, 2.0], [1.0, 0.0, 1.0, 2.0]]


class OutputSafetyTest(unittest.TestCase):
    def cases(self):
        for entrypoint in ENTRYPOINTS:
            for logged in (False, True):
                with self.subTest(entrypoint=entrypoint, logged=logged):
                    with tempfile.TemporaryDirectory() as directory:
                        yield entrypoint, logged, Path(directory)

    def paths(self, root, logged):
        flags = REPORTS + (LOG,) if logged else REPORTS
        return {flag: root / name for flag, name in flags}

    def solve(self, entrypoint, paths, logged, operator="<=", coefficient=1.0):
        command = [*entrypoint, "--objective_coeff", "[1.0]"]
        command += ["--constraints_coeff", f"[[{coefficient}]]"]
        command += ["--constraints_relational_operators", f'["{operator}"]']
        command += ["--constraints_rhs", "[2.0]"]
        for flag, path in paths.items():
            command += [flag, str(path)]
        if logged:
            command += ["--initial_pivots", "[]"]
        return subprocess.run(command, cwd="/app", capture_output=True, text=True)

    def assert_failure(self, entrypoint, root, paths, logged, error, **problem):
        # Fill every second destination, so that both kinds are covered.
        for path in list(paths.values())[::2]:
            if path.parent.is_dir() and not path.exists():
                path.write_bytes(b"sentinel " + path.name.encode())
        before = self.snapshot(root)
        result = self.solve(entrypoint, paths, logged, **problem)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Traceback (most recent call last):", result.stderr)
        self.assertRegex(result.stderr.strip().splitlines()[-1], rf"^{error}\b")
        # Equal snapshots also rule out leftover staging files.
        self.assertEqual(self.snapshot(root), before)

    @staticmethod
    def snapshot(root):
        return {
            str(path.relative_to(root)): path.read_bytes() if path.is_file() else None
            for path in root.rglob("*")
        }

    def test_success_replaces_reports(self):
        for entrypoint, logged, root in self.cases():
            paths = self.paths(root, logged)
            for path in paths.values():
                path.write_bytes(b"old report")
            result = self.solve(entrypoint, paths, logged)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(set(root.iterdir()), set(paths.values()))
            tableau, degeneracy, problem, basis = (paths[flag] for flag, _ in REPORTS)
            self.assertEqual(pickle.loads(tableau.read_bytes()), TABLEAU)
            self.assertEqual(pickle.loads(degeneracy.read_bytes()), {"degenerate": False})
            self.assertEqual(
                problem.read_text(),
                "maximize 1.00*x1\n\nsubject to:\n    1.00*x1 <= 2.00\n    x1 >= 0",
            )
            self.assertEqual(
                pickle.loads(basis.read_bytes()), {"basic_variables": {"x1": 2.0}}
            )
            if logged:
                lines = paths[LOG[0]].read_text().splitlines()
                pivot = {"step": 1, "phase": 2, "enter_column": "x1", "leave_row": "R0"}
                self.assertEqual(
                    [json.loads(line) for line in lines], [{**pivot, "tableau": TABLEAU}]
                )

    def test_invalid_operator(self):
        for entrypoint, logged, root in self.cases():
            paths = self.paths(root, logged)
            self.assert_failure(entrypoint, root, paths, logged, "ValueError", operator="<")

    def test_unbounded(self):
        for entrypoint, logged, root in self.cases():
            paths = self.paths(root, logged)
            self.assert_failure(
                entrypoint, root, paths, logged, "Exception", coefficient=-1.0
            )

    def test_missing_parent(self):
        for entrypoint, logged, root in self.cases():
            for flag in ["--basic_variables_file"] + ([LOG[0]] if logged else []):
                paths = self.paths(root, logged)
                paths[flag] = root / "missing" / "report"
                self.assert_failure(entrypoint, root, paths, logged, "FileNotFoundError")

    def test_directory_destination(self):
        for entrypoint, logged, root in self.cases():
            for flag in ["--basic_variables_file"] + ([LOG[0]] if logged else []):
                paths = self.paths(root, logged)
                paths[flag] = root / f"directory{flag}"
                paths[flag].mkdir()
                self.assert_failure(entrypoint, root, paths, logged, "IsADirectoryError")


if __name__ == "__main__":
    unittest.main()
