"""Verify that grader infrastructure/startup failures are distinct from scored candidate errors."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

TESTS_DIR = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "kernelbench"
    / "task-template"
    / "tests"
)
TEST_SH = TESTS_DIR / "test.sh"
GRADE_PY = TESTS_DIR / "grade.py"


class GraderFailureDistinctionTest(unittest.TestCase):
    def _run_test_sh(
        self,
        *,
        stub_files: dict[str, str],
        with_solution: bool = True,
        variant: str = "kernelbench",
    ) -> tuple[subprocess.CompletedProcess[str], Path]:
        tmp = Path(tempfile.mkdtemp(prefix="kb-grader-test-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))

        stubs_dir = tmp / "stubs"
        stubs_dir.mkdir()
        for rel, content in stub_files.items():
            target = stubs_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(textwrap.dedent(content))

        # Put a `python` shim on PATH pointing to the current interpreter so test.sh works
        # in environments where only python3 is installed.
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        py_shim = bin_dir / "python"
        py_shim.symlink_to(sys.executable)

        verifier_dir = tmp / "verifier"
        ref_path = tmp / "reference.py"
        ref_path.write_text("class Model:\n    pass\n")
        sol_path = tmp / "solution.py"
        if with_solution:
            sol_path.write_text("class ModelNew:\n    pass\n")

        env = os.environ.copy()
        env.update(
            {
                "PATH": f"{bin_dir}:{env.get('PATH', '')}",
                "PYTHONPATH": str(stubs_dir),
                "KB_VARIANT": variant,
                "KB_VERIFIER_DIR": str(verifier_dir),
                "KB_GRADE_SCRIPT": str(GRADE_PY),
                "KB_REFERENCE_PATH": str(ref_path),
                "KB_SOLUTION_PATH": str(sol_path),
            }
        )
        proc = subprocess.run(
            ["bash", str(TEST_SH)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return proc, verifier_dir

    @staticmethod
    def _ok_torch_stub() -> str:
        return """
        float32 = "float32"

        class _Cuda:
            @staticmethod
            def get_device_name(idx):
                return "Stub-H100"

        cuda = _Cuda()

        def device(spec):
            return spec
        """

    def test_evaluator_startup_import_failure_does_not_write_zero_reward(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": "raise ImportError('missing cuda extension')\n",
            }
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((verifier_dir / "reward.json").exists())
        self.assertFalse((verifier_dir / "reward.txt").exists())
        self.assertIn("ImportError", (verifier_dir / "grade.log").read_text())

    def test_evaluator_startup_cuda_failure_does_not_write_zero_reward(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": """
                float32 = "float32"

                class _Cuda:
                    @staticmethod
                    def get_device_name(idx):
                        raise RuntimeError("CUDA driver initialization failed")

                cuda = _Cuda()

                def device(spec):
                    return spec
                """,
            }
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((verifier_dir / "reward.json").exists())
        self.assertFalse((verifier_dir / "reward.txt").exists())
        self.assertIn("CUDA driver initialization failed", (verifier_dir / "grade.log").read_text())

    def test_compile_lock_infra_failure_preserves_missing_attempt(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": """
                def eval_kernel_against_ref(*args, **kwargs):
                    return None
                """,
            }
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((verifier_dir / "reward.json").exists())
        self.assertFalse((verifier_dir / "reward.txt").exists())
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertTrue(details["infra_error"])
        self.assertEqual(details["error"], "eval returned None")

    def test_candidate_compile_error_scores_zero_and_exits_cleanly(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": """
                from types import SimpleNamespace

                def eval_kernel_against_ref(*args, **kwargs):
                    return SimpleNamespace(
                        compiled=False,
                        correctness=False,
                        runtime=-1.0,
                        ref_runtime=1.25,
                        metadata={"compilation_error": "nvcc syntax error"},
                    )
                """,
            }
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward, {"reward": 0, "correct": 0, "compiled": 0, "fast_1": 0, "speedup": 0.0})
        self.assertEqual((verifier_dir / "reward.txt").read_text().strip(), "0")
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertFalse(details["compiled"])
        self.assertFalse(details["correct"])

    def test_missing_solution_scores_zero_and_exits_cleanly(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={"torch.py": self._ok_torch_stub()},
            with_solution=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward["reward"], 0)
        self.assertEqual((verifier_dir / "reward.txt").read_text().strip(), "0")
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertEqual(details["error"], "no /workspace/solution.py")


if __name__ == "__main__":
    unittest.main()
