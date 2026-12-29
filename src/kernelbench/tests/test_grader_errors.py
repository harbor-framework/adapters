"""Verify grader isolation, failure classification, KBV baseline cleanup, and adapter config."""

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
        hidden_content: str | None = None,
        variant: str = "kernelbench",
        preexisting_files: dict[str, str] | None = None,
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
        if preexisting_files:
            verifier_dir.mkdir(parents=True, exist_ok=True)
            for name, content in preexisting_files.items():
                (verifier_dir / name).write_text(content)

        ref_path = tmp / "reference.py"
        ref_path.write_text("class Model:\n    pass\n")
        sol_path = tmp / "solution.py"
        if with_solution:
            sol_path.write_text("class ModelNew:\n    pass\n")
        hidden_path = tmp / "hidden.py"
        if with_hidden:
            hidden_path.write_text(
                textwrap.dedent(hidden_content)
                if hidden_content is not None
                else "_PROB_PATH = '/tests/reference.py'\n\ndef get_hidden_inputs():\n    return [[1.0]]\n"
            )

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
        import os
        from contextlib import nullcontext
        from pathlib import Path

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

            @staticmethod
            def empty_cache():
                vdir = os.environ.get("KB_VERIFIER_DIR")
                if vdir:
                    Path(vdir).mkdir(parents=True, exist_ok=True)
                    with open(Path(vdir) / "cuda_events.log", "a") as f:
                        f.write("empty_cache\\n")

            @staticmethod
            def reset_peak_memory_stats(device=None):
                vdir = os.environ.get("KB_VERIFIER_DIR")
                if vdir:
                    Path(vdir).mkdir(parents=True, exist_ok=True)
                    with open(Path(vdir) / "cuda_events.log", "a") as f:
                        f.write("reset_peak_memory_stats\\n")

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

    def test_stale_details_json_removed_on_stage1_failure(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": "raise ImportError('broken env')\n",
            },
            preexisting_files={
                "details.json": '{"stale": true}',
                "reward.json": '{"reward": 1}',
                "reward.txt": "1",
            },
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((verifier_dir / "details.json").exists())
        self.assertFalse((verifier_dir / "reward.json").exists())
        self.assertFalse((verifier_dir / "reward.txt").exists())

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
                    print("[Eval] Lock file error during compilation, Please retry. Error: [Errno 2] No such file or directory: '/tmp/build/lock'")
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

    def test_kb_candidate_file_not_found_none_scores_zero(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": """
                def eval_kernel_against_ref(*args, **kwargs):
                    print("[Eval] Lock file error during compilation, Please retry. Error: [Errno 2] No such file or directory: '/nonexistent/candidate_asset.bin'")
                    return None
                """,
            }
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward["reward"], 0)
        self.assertEqual((verifier_dir / "reward.txt").read_text().strip(), "0")
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertFalse(details.get("infra_error", False))
        self.assertIn("candidate_asset.bin", details["error"])

    def test_kb_candidate_block_size_filename_with_lock_substring_scores_zero(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": """
                def eval_kernel_against_ref(*args, **kwargs):
                    print("[Eval] Lock file error during compilation, Please retry. Error: [Errno 2] No such file or directory: '/workspace/block_size.json'")
                    return None
                """,
            }
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward["reward"], 0)
        self.assertEqual((verifier_dir / "reward.txt").read_text().strip(), "0")
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertFalse(details.get("infra_error", False))
        self.assertIn("block_size.json", details["error"])

    def test_kb_candidate_runtime_error_with_lock_substring_scores_zero(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": """
                def eval_kernel_against_ref(*args, **kwargs):
                    print("[Eval] Lock file error during compilation, Please retry. Error: ValueError: invalid block_size 0")
                    return None
                """,
            }
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward["reward"], 0)
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertFalse(details.get("infra_error", False))
        self.assertIn("invalid block_size", details["error"])

    def test_kb_candidate_lock_prefix_filenames_score_zero(self) -> None:
        for path in (
            "/workspace/lock.json",
            "/workspace/lock-params.json",
            "/workspace/lock-file.json",
            "/workspace/lock_file.json",
            "/workspace/lockfile.json",
            "/workspace/filebaton.json",
            "filebaton.json",
        ):
            with self.subTest(path=path):
                proc, verifier_dir = self._run_test_sh(
                    stub_files={
                        "torch.py": self._ok_torch_stub(),
                        "kernelbench/__init__.py": "",
                        "kernelbench/eval.py": f"""
                        def eval_kernel_against_ref(*args, **kwargs):
                            print("[Eval] Lock file error during compilation, Please retry. Error: [Errno 2] No such file or directory: '{path}'")
                            return None
                        """,
                    }
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                reward = json.loads((verifier_dir / "reward.json").read_text())
                self.assertEqual(reward["reward"], 0)
                self.assertEqual((verifier_dir / "reward.txt").read_text().strip(), "0")
                details = json.loads((verifier_dir / "details.json").read_text())
                self.assertFalse(details.get("infra_error", False))
                self.assertIn(Path(path).name, details["error"])

    def test_kb_real_dot_lock_and_filebaton_errors_remain_infra(self) -> None:
        for err_msg in (
            "[Errno 17] File exists: '/tmp/torch_extensions/kernel.lock'",
            "FileBaton timeout waiting for build directory",
        ):
            with self.subTest(err_msg=err_msg):
                proc, verifier_dir = self._run_test_sh(
                    stub_files={
                        "torch.py": self._ok_torch_stub(),
                        "kernelbench/__init__.py": "",
                        "kernelbench/eval.py": f"""
                        def eval_kernel_against_ref(*args, **kwargs):
                            print("[Eval] Lock file error during compilation, Please retry. Error: {err_msg}")
                            return None
                        """,
                    }
                )
                self.assertNotEqual(proc.returncode, 0)
                self.assertFalse((verifier_dir / "reward.json").exists())
                self.assertFalse((verifier_dir / "reward.txt").exists())
                details = json.loads((verifier_dir / "details.json").read_text())
                self.assertTrue(details["infra_error"])

    def test_stage2_worker_import_failure_before_ready_is_infra_error(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": """
                import sys

                if "--worker-eval" in sys.argv:
                    raise ImportError("unprivileged worker cannot import kernelbench.eval")

                def eval_kernel_against_ref(*args, **kwargs):
                    raise AssertionError("should fail before eval")
                """,
            }
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((verifier_dir / "reward.json").exists())
        self.assertFalse((verifier_dir / "reward.txt").exists())
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertTrue(details["infra_error"])
        self.assertIn("failed during startup", details["error"])

    def test_stage2_worker_cuda_failure_before_ready_is_infra_error(self) -> None:
        torch_stub = textwrap.dedent(self._ok_torch_stub()) + "\n" + textwrap.dedent(
            """
            import sys
            _orig_get_device_name = _Cuda.get_device_name

            @staticmethod
            def _stage2_fail_get_device_name(idx):
                if "--worker-eval" in sys.argv:
                    raise RuntimeError("CUDA permission denied for nobody")
                return _orig_get_device_name(idx)

            _Cuda.get_device_name = _stage2_fail_get_device_name
            """
        )
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": torch_stub,
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": """
                def eval_kernel_against_ref(*args, **kwargs):
                    raise AssertionError("should fail before eval")
                """,
            }
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((verifier_dir / "reward.json").exists())
        self.assertFalse((verifier_dir / "reward.txt").exists())
        self.assertIn(
            "CUDA permission denied for nobody", (verifier_dir / "grade.log").read_text()
        )
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertTrue(details["infra_error"])
        self.assertIn("failed during startup", details["error"])

    def test_kbv_hidden_prob_path_rewritten_for_stage2_worker(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            variant="kernelbench-verified",
            hidden_content="""
            import importlib.util
            import os
            from pathlib import Path

            _PROB_PATH = '/tests/reference.py'

            def get_hidden_inputs():
                prob = Path(_PROB_PATH).resolve()
                work_home = Path(os.environ['HOME']).resolve()
                work_tmp = Path(os.environ['TMPDIR']).resolve()
                assert not prob.is_relative_to(work_home), f'ref inside HOME: {prob} in {work_home}'
                assert not prob.is_relative_to(work_tmp), f'ref inside TMPDIR: {prob} in {work_tmp}'
                spec = importlib.util.spec_from_file_location('_prob', _PROB_PATH)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return [[hasattr(mod, 'Model')]]
            """,
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "src/__init__.py": "",
                "src/eval.py": """
                from types import SimpleNamespace
                import torch

                class _Model:
                    def to(self, *args, **kwargs):
                        return self

                def load_hidden_inputs(path):
                    # Stage 1 validates the file exists; Stage 2 replaces this with in-memory loader.
                    return [[True]]

                def load_original_model_and_inputs(ref, ns):
                    return _Model, lambda: [], lambda: [torch.Tensor()]

                def set_seed(s):
                    pass

                def time_execution_with_cuda_event(*args, **kwargs):
                    return [4.0]

                def get_memory_stats(*args, **kwargs):
                    return {"peak_bytes": 2048}

                def get_timing_stats(times):
                    return {"mean": 4.0}

                def eval_kernel_against_ref(*args, **kwargs):
                    assert load_hidden_inputs("<hidden>") == [[True]]
                    return SimpleNamespace(
                        compiled=True,
                        correctness=True,
                        runtime=2.0,
                        peak_memory=1024,
                        metadata={},
                    )
                """,
            },
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward["reward"], 1)
        self.assertEqual(reward["fast_1"], 1)
        self.assertEqual(reward["speedup"], 2.0)
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertEqual(details["mem_eff"], 2.0)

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
            {"reward": 0, "correct": 0, "compiled": 0, "fast_1": 0, "speedup": 0.0},
        )
        self.assertEqual((verifier_dir / "reward.txt").read_text().strip(), "0")
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertFalse(details["compiled"])
        self.assertFalse(details["correct"])
        self.assertIn("TypeError", details["error"])

    def test_candidate_sys_exit_0_and_forged_reward_scores_zero(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": """
                import os, sys
                from pathlib import Path

                def eval_kernel_against_ref(*args, **kwargs):
                    vdir = Path(os.environ["KB_VERIFIER_DIR"])
                    (vdir / "reward.json").write_text('{"reward": 1, "correct": 1, "compiled": 1, "fast_1": 1, "speedup": 99.0}')
                    (vdir / "reward.txt").write_text("1")
                    sys.exit(0)
                """,
            }
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward["reward"], 0)
        self.assertEqual((verifier_dir / "reward.txt").read_text().strip(), "0")
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertIn("SystemExit", details["error"])

    def test_candidate_os_exit_0_and_forged_reward_scores_zero(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": """
                import os
                from pathlib import Path

                def eval_kernel_against_ref(*args, **kwargs):
                    vdir = Path(os.environ["KB_VERIFIER_DIR"])
                    (vdir / "reward.json").write_text('{"reward": 1, "correct": 1, "compiled": 1, "fast_1": 1, "speedup": 99.0}')
                    (vdir / "reward.txt").write_text("1")
                    os._exit(0)
                """,
            }
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward["reward"], 0)
        self.assertEqual((verifier_dir / "reward.txt").read_text().strip(), "0")
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertIn("exited abnormally", details["error"])

    def test_candidate_sys_exit_1_scores_zero_not_infra_error(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "kernelbench/__init__.py": "",
                "kernelbench/eval.py": """
                import sys

                def eval_kernel_against_ref(*args, **kwargs):
                    sys.exit(1)
                """,
            }
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward["reward"], 0)
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertFalse(details.get("infra_error", False))
        self.assertIn("SystemExit: 1", details["error"])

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

    def test_kbv_measures_tf32_baseline_before_candidate_clears_cache_and_handles_sticky_cuda(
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

                def _log(event):
                    vdir = Path(os.environ["KB_VERIFIER_DIR"])
                    vdir.mkdir(parents=True, exist_ok=True)
                    with open(vdir / "order.txt", "a") as f:
                        f.write(event + "\\n")

                class _Model:
                    def to(self, *args, **kwargs):
                        return self

                def load_hidden_inputs(path):
                    _log("stage1_load_hidden")
                    return [[torch.Tensor()]]

                def load_original_model_and_inputs(ref, ns):
                    _log("baseline_load")
                    return _Model, lambda: [], lambda: [torch.Tensor()]

                def set_seed(s):
                    pass

                def time_execution_with_cuda_event(*args, **kwargs):
                    _log("baseline_time")
                    assert torch.get_float32_matmul_precision() == "high"
                    assert torch.backends.cudnn.allow_tf32 is True
                    return [2.0, 2.0]

                def get_memory_stats(*args, **kwargs):
                    _log("baseline_mem")
                    return {"peak_bytes": 1024}

                def get_timing_stats(times):
                    return {"mean": sum(times) / len(times)}

                def eval_kernel_against_ref(*args, **kwargs):
                    _log("eval_candidate")
                    assert load_hidden_inputs("<hidden>") == [[1.0]]
                    raise RuntimeError("CUDA error: an illegal memory access was encountered")
                """,
            },
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(
            (verifier_dir / "order.txt").read_text().splitlines(),
            [
                "stage1_load_hidden",
                "baseline_load",
                "baseline_time",
                "baseline_mem",
                "eval_candidate",
            ],
        )
        cuda_events = (verifier_dir / "cuda_events.log").read_text().splitlines()
        self.assertIn("empty_cache", cuda_events)
        self.assertIn("reset_peak_memory_stats", cuda_events)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward["reward"], 0)
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertEqual(details["baseline"], "torch_tf32")
        self.assertIn("illegal memory access", details["error"])

    def test_kbv_broken_hidden_inputs_fails_in_stage1_as_infra(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            variant="kernelbench-verified",
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "src/__init__.py": "",
                "src/eval.py": """
                def load_hidden_inputs(path):
                    return None
                """,
            },
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((verifier_dir / "reward.json").exists())
        self.assertFalse((verifier_dir / "reward.txt").exists())
        self.assertIn("[Hidden] FATAL:", (verifier_dir / "grade.log").read_text())

    def test_kbv_hidden_fatal_in_stage2_routes_to_fail_infra(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            variant="kernelbench-verified",
            hidden_content="""
            _PROB_PATH = '/tests/reference.py'

            def get_hidden_inputs():
                raise RuntimeError("corrupted hidden generator in Stage 2")
            """,
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "src/__init__.py": "",
                "src/eval.py": """
                import torch

                class _Model:
                    def to(self, *args, **kwargs):
                        return self

                def load_hidden_inputs(path):
                    return [[torch.Tensor()]]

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
                    if load_hidden_inputs("<hidden>") is None:
                        raise RuntimeError("[Hidden] FATAL: use_hidden_tests=True but failed to load <hidden>")
                    raise AssertionError("expected hidden loader failure")
                """,
            },
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((verifier_dir / "reward.json").exists())
        self.assertFalse((verifier_dir / "reward.txt").exists())
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertTrue(details["infra_error"])
        self.assertIn("[Hidden] FATAL:", details["error"])

    def test_kbv_candidate_spoofed_hidden_fatal_scores_zero(self) -> None:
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

                def load_hidden_inputs(path):
                    return [[torch.Tensor()]]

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
                    assert load_hidden_inputs("<hidden>") == [[1.0]]
                    raise RuntimeError("[Hidden] FATAL: spoofed by adversarial candidate")
                """,
            },
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward["reward"], 0)
        self.assertEqual((verifier_dir / "reward.txt").read_text().strip(), "0")
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertFalse(details.get("infra_error", False))
        self.assertIn("spoofed by adversarial candidate", details["error"])

    def test_kbv_candidate_lock_prefix_filename_scores_zero(self) -> None:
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

                def load_hidden_inputs(path):
                    return [[torch.Tensor()]]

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
                    print("[Eval] Lock file error during compilation, Please retry. Error: [Errno 2] No such file or directory: '/workspace/lock.json'")
                    return None
                """,
            },
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        reward = json.loads((verifier_dir / "reward.json").read_text())
        self.assertEqual(reward["reward"], 0)
        self.assertEqual((verifier_dir / "reward.txt").read_text().strip(), "0")
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertFalse(details.get("infra_error", False))
        self.assertIn("lock.json", details["error"])

    def test_kbv_missing_prob_path_fails_closed_as_infra(self) -> None:
        proc, verifier_dir = self._run_test_sh(
            variant="kernelbench-verified",
            hidden_content="""
            def get_hidden_inputs():
                return [[1.0]]
            """,
            stub_files={
                "torch.py": self._ok_torch_stub(),
                "src/__init__.py": "",
                "src/eval.py": """
                import torch

                class _Model:
                    def to(self, *args, **kwargs):
                        return self

                def load_hidden_inputs(path):
                    return [[torch.Tensor()]]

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
                    raise AssertionError("should fail closed before Stage 2")
                """,
            },
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((verifier_dir / "reward.json").exists())
        self.assertFalse((verifier_dir / "reward.txt").exists())
        details = json.loads((verifier_dir / "details.json").read_text())
        self.assertTrue(details["infra_error"])
        self.assertIn("_PROB_PATH", details["error"])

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

                def load_hidden_inputs(path):
                    return [[torch.Tensor()]]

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
        self.assertEqual(task_toml.count('network_mode = "no-network"'), 2)
        self.assertIn("gpus = 1", task_toml)
        self.assertIn('gpu_types = ["H100", "H200", "B200", "B300"]', task_toml)
        self.assertIn('environment_mode = "separate"', task_toml)

        instruction_tpl = (TEMPLATE_DIR / "instruction.md").read_text()
        self.assertNotIn("H100 (sm_90)", instruction_tpl)
        self.assertIn("torch.cuda.get_device_capability()", instruction_tpl)
        self.assertIn("CUDA 13.0", instruction_tpl)

        dockerfile_tpl = (TEMPLATE_DIR / "environment" / "Dockerfile").read_text()
        rendered = dockerfile_tpl.format(
            kb_rev="abc",
            kbv_rev="def",
            kb_repo="https://example.invalid/kb.git",
            kbv_repo="https://example.invalid/kbv.git",
            copies="reference.py check.py",
        )
        self.assertIn(
            "FROM docker.io/pytorch/pytorch:2.9.1-cuda13.0-cudnn9-devel",
            rendered,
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

        pyproject = (ADAPTER_ROOT / "pyproject.toml").read_text()
        self.assertIn("[dependency-groups]", pyproject)
        self.assertIn("pytest", pyproject)

    def test_task_ids_accepts_short_id_and_full_slug_and_renders_check_variant(
        self,
    ) -> None:
        cache_dir = Path.home() / ".cache" / "harbor-kernelbench"
        if not (cache_dir / "KernelBench" / ".git").exists():
            self.skipTest("local upstream cache not present")

        sys.path.insert(0, str(ADAPTER_ROOT / "src"))
        from kernelbench.adapter import KernelBenchAdapter

        tmp = Path(tempfile.mkdtemp(prefix="kb-adapter-gen-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))

        kb_out = tmp / "kb"
        KernelBenchAdapter(
            output_dir=kb_out,
            variant="kernelbench",
            levels=[1],
            task_ids=[
                "kernelbench-l1-001",
                "kernelbench-l1-002-standard-matrix-multiplication",
            ],
            source_dir=cache_dir,
        ).run()
        generated = sorted(p.name for p in kb_out.iterdir() if p.is_dir())
        self.assertEqual(
            generated,
            [
                "kernelbench-l1-001-square-matrix-multiplication",
                "kernelbench-l1-002-standard-matrix-multiplication",
            ],
        )
        self.assertFalse(
            (kb_out / generated[0] / "environment" / "docker-compose.yaml").exists()
        )
        self.assertIn(
            'VARIANT = "kernelbench"',
            (kb_out / generated[0] / "environment" / "check.py").read_text(),
        )

        kbv_out = tmp / "kbv"
        KernelBenchAdapter(
            output_dir=kbv_out,
            variant="kernelbench-verified",
            levels=[1],
            task_ids=["kernelbench-verified-l1-001"],
            source_dir=cache_dir,
        ).run()
        kbv_task = kbv_out / "kernelbench-verified-l1-001-square-matrix-multiplication"
        self.assertIn(
            'VARIANT = "kernelbench-verified"',
            (kbv_task / "environment" / "check.py").read_text(),
        )


    def test_parity_split_is_fixed_30_stratified_and_shared(self) -> None:
        sys.path.insert(0, str(ADAPTER_ROOT / "src"))
        from kernelbench.adapter import BOTH_EXCLUDED, KBV_EXCLUDED, PARITY_PIDS, KernelBenchAdapter

        self.assertEqual(len(PARITY_PIDS), 30)
        self.assertEqual(sum(1 for l, _ in PARITY_PIDS if l == 1), 12)
        self.assertEqual(sum(1 for l, _ in PARITY_PIDS if l == 2), 12)
        self.assertEqual(sum(1 for l, _ in PARITY_PIDS if l == 3), 6)
        self.assertTrue({(1, 90), (1, 100), (3, 35), (3, 47)}.issubset(PARITY_PIDS))
        self.assertTrue(PARITY_PIDS.isdisjoint(BOTH_EXCLUDED | KBV_EXCLUDED))

        cache_dir = Path.home() / ".cache" / "harbor-kernelbench"
        if not (cache_dir / "KernelBench" / ".git").exists():
            return

        kb_pids = {
            (p.level, p.pid)
            for p in KernelBenchAdapter(
                output_dir=Path("/tmp/unused"),
                variant="kernelbench",
                split="parity",
                source_dir=cache_dir,
            ).problems()
        }
        kbv_pids = {
            (p.level, p.pid)
            for p in KernelBenchAdapter(
                output_dir=Path("/tmp/unused"),
                variant="kernelbench-verified",
                split="parity",
                source_dir=cache_dir,
            ).problems()
        }
        self.assertEqual(kb_pids, PARITY_PIDS)
        self.assertEqual(kbv_pids, PARITY_PIDS)


    def test_default_output_dir_separates_parity_split(self) -> None:
        sys.path.insert(0, str(ADAPTER_ROOT / "src"))
        from kernelbench.main import DATASETS_DIR, _default_output_dir

        self.assertEqual(_default_output_dir("kernelbench", "full"), DATASETS_DIR / "kernelbench")
        self.assertEqual(
            _default_output_dir("kernelbench", "parity"),
            DATASETS_DIR / "kernelbench-parity",
        )
        self.assertEqual(
            _default_output_dir("kernelbench-verified", "parity"),
            DATASETS_DIR / "kernelbench-verified-parity",
        )


if __name__ == "__main__":
    unittest.main()
