"""Verify grader failure handling, KBV baseline ordering, isolation, and adapter CLI behavior."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ADAPTER_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = ADAPTER_ROOT / "src" / "kernelbench" / "task-template"
TESTS_DIR = TEMPLATE_DIR / "tests"
TEST_SH = TESTS_DIR / "test.sh"
GRADE_PY = TESTS_DIR / "grade.py"


class GraderFailureDistinctionTest(unittest.TestCase):
    def _run_test_sh(
        self,
        *,
        stub_files: dict[str, str],
        with_solution: bool = True,
        with_hidden: bool = True,
        variant: str = "kernelbench",
    ) -> tuple[subprocess.CompletedProcess[str], Path]:
        tmp = Path(tempfile.mkdtemp(prefix="kb-grader-test-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))

        stubs_dir = tmp / "stubs"
        stubs_dir.mkdir()
        for rel, content in stub_files.items():
            target = stubs_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(textwrap.dedent(content))

        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "python").symlink_to(sys.executable)

        verifier_dir = tmp / "verifier"
        ref_path = tmp / "reference.py"
        ref_path.write_text("class Model:\n    pass\n")
        sol_path = tmp / "solution.py"
        if with_solution:
            sol_path.write_text("class ModelNew:\n    pass\n")
        hidden_path = tmp / "hidden.py"
        if with_hidden:
            hidden_path.write_text("# hidden inputs\n")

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
                "KB_HIDDEN_PATH": str(hidden_path),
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
        from contextlib import nullcontext

        float32 = "float32"

        class Tensor:
            def __init__(self, is_float=True):
                self._is_float = is_float

            def is_floating_point(self):
                return self._is_float

            def to(self, *args, **kwargs):
                return self

        class _Cuda:
            @staticmethod
            def get_device_name(idx):
                return "Stub-H100"

        class _Cudnn:
            allow_tf32 = False

        class _Backends:
            cudnn = _Cudnn()

        cuda = _Cuda()
        backends = _Backends()
        _matmul_precision = "highest"

        def device(spec):
            return spec

        def no_grad():
            return nullcontext()

        def get_float32_matmul_precision():
            return _matmul_precision

        def set_float32_matmul_precision(val):
            global _matmul_precision
            _matmul_precision = val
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
        self.assertIn(
            "CUDA driver initialization failed", (verifier_dir / "grade.log").read_text()
        )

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
        self.assertEqual(
            reward,
            {"reward": 0, "correct": 0, "compiled": 0, "fast_1": 0, "speedup": 0.0},
        )
        self.assertEqual((verifier_dir / "reward.txt").read_text().strip(), "0")
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertFalse(details["compiled"])
        self.assertFalse(details["correct"])

    def test_candidate_uncaught_exception_scores_zero_and_exits_cleanly(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": """
                def eval_kernel_against_ref(*args, **kwargs):
                    raise TypeError("ModelNew.__init__() missing 1 required positional argument")
                """,
            }
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(
            reward,
            {"reward": 0, "correct": 0, "compiled": 0, "fast_1": 0, "speedup": 0},
        )
        self.assertEqual((verifier_dir / "reward.txt").read_text().strip(), "0")
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertFalse(details["compiled"])
        self.assertFalse(details["correct"])
        self.assertIn("TypeError", details["error"])

    def test_missing_solution_scores_zero_and_exits_cleanly(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": """
                def eval_kernel_against_ref(*args, **kwargs):
                    raise AssertionError("should not evaluate when solution is absent")
                """,
            },
            with_solution=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward["reward"], 0)
        self.assertEqual((verifier_dir / "reward.txt").read_text().strip(), "0")
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertEqual(details["error"], "no /workspace/solution.py")

    def test_kbv_measures_tf32_baseline_before_candidate_and_handles_sticky_cuda(
        self,
    ) -> None:
        proc, verifier_dir = self._run_test_sh(
            variant="kernelbench-verified",
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "src/__init__.py": "",
                "src/eval.py": """
                import os
                from pathlib import Path
                import torch

                ORDER = []

                class _Model:
                    def to(self, *args, **kwargs):
                        return self

                def load_original_model_and_inputs(ref, ns):
                    ORDER.append("baseline_load")
                    return _Model, lambda: [], lambda: [torch.Tensor()]

                def set_seed(s):
                    pass

                def time_execution_with_cuda_event(*args, **kwargs):
                    ORDER.append("baseline_time")
                    assert torch.get_float32_matmul_precision() == "high"
                    assert torch.backends.cudnn.allow_tf32 is True
                    return [2.0, 2.0]

                def get_memory_stats(*args, **kwargs):
                    ORDER.append("baseline_mem")
                    return {"peak_bytes": 1024}

                def get_timing_stats(times):
                    return {"mean": sum(times) / len(times)}

                def eval_kernel_against_ref(*args, **kwargs):
                    ORDER.append("eval_candidate")
                    Path(os.environ["KB_VERIFIER_DIR"]).mkdir(parents=True, exist_ok=True)
                    (Path(os.environ["KB_VERIFIER_DIR"]) / "order.txt").write_text(",".join(ORDER))
                    raise RuntimeError("CUDA error: an illegal memory access was encountered")
                """,
            },
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(
            (verifier_dir / "order.txt").read_text(),
            "baseline_load,baseline_time,baseline_mem,eval_candidate",
        )
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward["reward"], 0)
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertEqual(details["baseline"], "torch_tf32")
        self.assertIn("illegal memory access", details["error"])

    def test_kbv_compile_lock_returns_none_preserves_missing_attempt(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            variant="kernelbench-verified",
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "src/__init__.py": "",
                "src/eval.py": """
                import torch

                class _Model:
                    def to(self, *args, **kwargs):
                        return self

                def load_original_model_and_inputs(ref, ns):
                    return _Model, lambda: [], lambda: [torch.Tensor()]

                def set_seed(s):
                    pass

                def time_execution_with_cuda_event(*args, **kwargs):
                    return [2.0]

                def get_memory_stats(*args, **kwargs):
                    return {"peak_bytes": 1024}

                def get_timing_stats(times):
                    return {"mean": 2.0}

                def eval_kernel_against_ref(*args, **kwargs):
                    return None
                """,
            },
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((verifier_dir / "reward.json").exists())
        self.assertFalse((verifier_dir / "reward.txt").exists())
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertTrue(details["infra_error"])
        self.assertEqual(details["error"], "eval returned None")

    def test_kbv_missing_hidden_file_is_startup_failure(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            variant="kernelbench-verified",
            with_hidden=False,
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "src/__init__.py": "",
                "src/eval.py": "",
            },
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((verifier_dir / "reward.json").exists())
        self.assertFalse((verifier_dir / "reward.txt").exists())
        self.assertIn("missing hidden test file", (verifier_dir / "grade.log").read_text())


class TemplateAndAdapterConfigTest(unittest.TestCase):
    def test_template_isolation_and_gpu_config(self) -> None:
        self.assertFalse((TEMPLATE_DIR / "environment" / "docker-compose.yaml").exists())

        task_toml = (TEMPLATE_DIR / "task.toml").read_text()
        self.assertIn('network_mode = "no-network"', task_toml)
        self.assertIn("gpus = 1", task_toml)
        self.assertIn('environment_mode = "separate"', task_toml)

        dockerfile_tpl = (TEMPLATE_DIR / "environment" / "Dockerfile").read_text()
        rendered = dockerfile_tpl.format(
            kb_rev="abc",
            kbv_rev="def",
            kb_repo="https://example.invalid/kb.git",
            kbv_repo="https://example.invalid/kbv.git",
            copies="reference.py check.py",
        )
        self.assertIn(
            "find /opt/KernelBench -mindepth 1 -maxdepth 1 ! -name src -exec rm -rf {} +",
            rendered,
        )
        self.assertIn(
            "find /opt/kbv -mindepth 1 -maxdepth 1 ! -name src -exec rm -rf {} +",
            rendered,
        )

        for name in ("run_kernelbench.yaml", "run_kernelbench-verified.yaml"):
            cfg = (ADAPTER_ROOT / name).read_text()
            self.assertNotIn("n_attempts:", cfg)
            self.assertNotIn("orchestrator:", cfg)
            self.assertIn("n_samples: 1", cfg)
            self.assertIn("n_concurrent_trials: 1", cfg)

    def test_task_ids_accepts_short_id_and_full_slug(self) -> None:
        cache_dir = Path.home() / ".cache" / "harbor-kernelbench"
        if not (cache_dir / "KernelBench" / ".git").exists():
            self.skipTest("local upstream cache not present")

        sys.path.insert(0, str(ADAPTER_ROOT / "src"))
        from kernelbench.adapter import KernelBenchAdapter

        tmp = Path(tempfile.mkdtemp(prefix="kb-adapter-gen-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))

        adapter = KernelBenchAdapter(
            output_dir=tmp,
            variant="kernelbench",
            levels=[1],
            task_ids=[
                "kernelbench-l1-001",
                "kernelbench-l1-002-standard-matrix-multiplication",
            ],
            source_dir=cache_dir,
        )
        adapter.run()
        generated = sorted(p.name for p in tmp.iterdir() if p.is_dir())
        self.assertEqual(
            generated,
            [
                "kernelbench-l1-001-square-matrix-multiplication",
                "kernelbench-l1-002-standard-matrix-multiplication",
            ],
        )
        self.assertFalse(
            (tmp / generated[0] / "environment" / "docker-compose.yaml").exists()
        )
        rendered_df = (tmp / generated[0] / "environment" / "Dockerfile").read_text()
        self.assertIn("-exec rm -rf {} +", rendered_df)


if __name__ == "__main__":
    unittest.main()
