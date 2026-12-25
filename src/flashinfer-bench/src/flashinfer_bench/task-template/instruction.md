Optimize the GPU kernel for `@@DEFINITION@@` on an NVIDIA @@TARGET_GPU@@.

The unchanged FlashInfer-Trace definition (including its mathematical reference)
and workloads are in `/workspace/data`. Produce a FlashInfer-Bench `Solution`
JSON at `/workspace/solution.json`, with embedded source files and a valid
`BuildSpec` (full schema: `/opt/flashinfer-bench/flashinfer_bench/data/solution.py`).
Do not use `baseline` as your `author`.

Example `/workspace/solution.json`:

```json
{
  "name": "my_kernel",
  "definition": "@@DEFINITION@@",
  "author": "agent",
  "spec": {
    "language": "triton",
    "target_hardware": ["@@TARGET_GPU@@"],
    "entry_point": "main.py::run",
    "destination_passing_style": false
  },
  "sources": [
    {
      "path": "main.py",
      "content": "def run(...):\n    return ...\n"
    }
  ]
}
```

Important `BuildSpec` notes:
- `destination_passing_style` defaults to `true`, which expects `run(*inputs, *outputs)`
  writing into pre-allocated output tensors. If your `run(...)` returns output
  tensors like `definition.reference`, set `"destination_passing_style": false`.
- For CUDA C++ (`"language": "cuda"`), `binding` defaults to `"tvm-ffi"` when
  omitted; set `"binding": "torch"` if submitting a PyTorch C++/pybind11 extension.

All released workloads for this definition are evaluated in a separate verifier
with the pinned upstream evaluator. The score is upstream average speedup against
the released baseline; any failed candidate trace or missing/invalid submission
scores `0.0`.
