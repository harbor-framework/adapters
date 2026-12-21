"""Grade /workspace/solution.py against /tests/reference.py on this GPU.

kernelbench           upstream kernelbench.eval.eval_kernel_against_ref: 5 seeded
                      correctness trials (atol=rtol=1e-4), 100 cuda-event timing
                      trials, speedup = PyTorch fp32 eager time / kernel time.
kernelbench-verified  facebookresearch/kernel_bench_verified src.eval: the same plus
                      the 4 hidden input distributions must all pass (atol=rtol=1e-3);
                      speedup is against PyTorch with TF32 enabled on the same
                      inputs and timer; peak memory is recorded.

reward = correct (0/1). fast_1 (correct and speedup > 1) and speedup are reported as
extra metrics; KernelBench's headline fast_p is the mean of fast_1 over tasks.
"""

import json
import os
import sys
import traceback
from pathlib import Path

import torch

VARIANT = os.environ["KB_VARIANT"]
OUT = Path(os.environ.get("KB_VERIFIER_DIR", "/logs/verifier"))
SOL = Path(os.environ.get("KB_SOLUTION_PATH", "/workspace/solution.py"))
REF_PATH = Path(os.environ.get("KB_REFERENCE_PATH", "/tests/reference.py"))
HIDDEN_PATH = os.environ.get("KB_HIDDEN_PATH", "/tests/hidden.py")
N_CORRECT, N_PERF = 5, 100
ZERO = {"reward": 0, "correct": 0, "compiled": 0, "fast_1": 0, "speedup": 0}


def write(reward: dict, details: dict):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "reward.json").write_text(json.dumps(reward))
    (OUT / "reward.txt").write_text(str(reward["reward"]))
    (OUT / "details.json").write_text(json.dumps(details, indent=2, default=str))
    print(json.dumps(reward))


def fail_infra(details: dict, message: str):
    """Record an infrastructure failure without publishing a zero reward."""
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "details.json").write_text(
        json.dumps({**details, "infra_error": True, "error": message}, indent=2, default=str)
    )
    print(f"INFRA_ERROR: {message}", file=sys.stderr)
    sys.exit(1)


def measure_kbv_tf32_baseline(kbv, ref_src: str, device) -> tuple[float, int]:
    """Measure the trusted reference with TF32 enabled before executing candidate code."""
    Model, get_init_inputs, get_inputs = kbv.load_original_model_and_inputs(ref_src, {})

    def to_dev(x):  # cast floats only; int labels/indices keep their dtype
        if not isinstance(x, torch.Tensor):
            return x
        return (x.to(torch.float32) if x.is_floating_point() else x).to(device)

    with torch.no_grad():
        kbv.set_seed(42)
        init = [to_dev(x) for x in get_init_inputs()]
        kbv.set_seed(42)
        model = Model(*init).to(device=device, dtype=torch.float32)
        kbv.set_seed(42)
        inputs = [to_dev(x) for x in get_inputs()]
        prev = torch.get_float32_matmul_precision(), torch.backends.cudnn.allow_tf32
        try:
            torch.set_float32_matmul_precision("high")
            torch.backends.cudnn.allow_tf32 = True
            times = kbv.time_execution_with_cuda_event(
                model, *inputs, num_trials=N_PERF, verbose=False, device=device
            )
            base_mem = kbv.get_memory_stats(model, *inputs, device=device)["peak_bytes"]
        finally:
            torch.set_float32_matmul_precision(prev[0])
            torch.backends.cudnn.allow_tf32 = prev[1]
    return kbv.get_timing_stats(times)["mean"], base_mem


# Stage 1: startup and grader preconditions. Any failure here propagates as a non-zero
# exit without publishing a reward file.
REF = REF_PATH.read_text()
device = torch.device("cuda:0")
details = {"variant": VARIANT, "gpu": torch.cuda.get_device_name(0)}

if VARIANT == "kernelbench":
    from kernelbench.eval import eval_kernel_against_ref
elif VARIANT == "kernelbench-verified":
    sys.path.insert(0, "/opt/kbv")
    from src import eval as kbv

    if not Path(HIDDEN_PATH).exists():
        raise FileNotFoundError(f"missing hidden test file: {HIDDEN_PATH}")
else:
    raise ValueError(f"unsupported KB_VARIANT: {VARIANT!r}")

if not SOL.exists():
    write(ZERO, {**details, "error": "no /workspace/solution.py"})
    sys.exit(0)
sol = SOL.read_text()

# For kernelbench-verified, time the trusted TF32 reference *before* executing untrusted
# candidate code in-process, preventing sticky CUDA errors or state/monkey-patch pollution.
ref_ms = -1.0
base_mem = None
if VARIANT == "kernelbench-verified":
    ref_ms, base_mem = measure_kbv_tf32_baseline(kbv, REF, device)
    details.update(baseline="torch_tf32", baseline_peak_bytes=base_mem)

# Stage 2: evaluate the candidate solution. Match upstream's outer "Last level catch" so
# uncaught candidate bugs (e.g. TypeError/AssertionError in ModelNew init or sticky CUDA
# faults during cleanup) score 0 instead of crashing the verifier without a reward.
try:
    if VARIANT == "kernelbench":
        r = eval_kernel_against_ref(
            REF,
            sol,
            num_correct_trials=N_CORRECT,
            num_perf_trials=N_PERF,
            measure_performance=True,
            timing_method="cuda_event",
            device=device,
            precision=torch.float32,
            backend="cuda",
        )
    else:
        r = kbv.eval_kernel_against_ref(
            REF,
            sol,
            num_correct_trials=N_CORRECT,
            num_perf_trials=N_PERF,
            measure_performance=True,
            device=device,
            precision=torch.float32,
            hidden_test_path=HIDDEN_PATH,
        )
except Exception as exc:
    write(
        ZERO,
        {
            **details,
            "compiled": False,
            "correct": False,
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(),
        },
    )
    sys.exit(0)

if r is None:
    # Upstream returns None when the shared compile lock is contended.
    fail_infra(details, "eval returned None")

if VARIANT == "kernelbench":
    ref_ms = r.ref_runtime
elif r.correctness and getattr(r, "peak_memory", -1) > 0 and base_mem is not None:
    details["mem_eff"] = base_mem / r.peak_memory

compiled, correct = bool(r.compiled), bool(r.correctness)
speedup = ref_ms / r.runtime if correct and r.runtime > 0 and ref_ms > 0 else 0.0
details.update(
    compiled=compiled,
    correct=correct,
    runtime_ms=r.runtime,
    ref_runtime_ms=ref_ms,
    speedup=speedup,
    peak_memory=getattr(r, "peak_memory", None),
    metadata=r.metadata,
)
write(
    {
        "reward": int(correct),
        "correct": int(correct),
        "compiled": int(compiled),
        "fast_1": int(correct and speedup > 1.0),
        "speedup": round(speedup, 4),
    },
    details,
)
