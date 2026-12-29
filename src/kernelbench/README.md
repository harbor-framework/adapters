## KernelBench → Harbor Adapter

## Overview

This adapter turns the 250 problems of [KernelBench](https://github.com/ScalingIntelligence/KernelBench) (levels 1-3) into Harbor tasks. Each task gives the agent a PyTorch reference architecture (`Model`) and asks for a faster drop-in replacement (`ModelNew`) built on custom CUDA kernels. The answer is compiled and graded on a GPU.

The adapter produces two datasets from the same problems. They differ only in how a solution is graded, and both reuse the pinned upstream grading code (with a one-line patch to `_process_input_tensor` so integer tensors are not cast to float; see Notes & Caveats):

| Dataset | Tasks | Grader | Correctness | Speed baseline |
|---|---|---|---|---|
| `kernelbench` | 249 | [ScalingIntelligence/KernelBench](https://github.com/ScalingIntelligence/KernelBench) `kernelbench.eval` @ `423217d` | 5 seeded random inputs, atol = rtol = 1e-4 | PyTorch fp32 eager |
| `kernelbench-verified` | 246 | [facebookresearch/kernel_bench_verified](https://github.com/facebookresearch/kernel_bench_verified) `src.eval` @ `3fdf6fe` | the above, plus 4 hidden input distributions (×1, ×3, ×0.01, ×−1), atol = rtol = 1e-3 | PyTorch with TF32 enabled |

Tasks are excluded as follows. Both datasets drop L2-66: it applies training-mode dropout, so even the PyTorch reference fails its own correctness check. `kernelbench-verified` also drops L2-23, L2-80 and L2-83, which KernelBench-Verified removes from its leaderboard because their output is constant zero. That gives 250 − 1 = 249 tasks for `kernelbench` and 250 − 4 = 246 for `kernelbench-verified`.

The upstream harnesses are one-shot: they send the prompt to an LLM and grade its single reply. The adapter changes this in one way. It keeps each benchmark's prompt verbatim and appends a short section addressed to an agent: where to write the answer, a local `check.py` for testing, and the hardware available. The agent may then compile, test and profile freely within the time limit.

## What is KernelBench?

KernelBench ([Ouyang et al., 2025](https://arxiv.org/abs/2502.10517)) measures whether language models can write GPU kernels that are both correct and faster than PyTorch. It contains 250 problems at three levels: single operators (L1), fused operator sequences (L2), and full architectures (L3). The headline metric is **fast_p**: the fraction of problems where the generated kernel is correct and more than `p`× faster than the PyTorch reference. `fast_1` is the usual summary.

[KernelBench-Verified](https://github.com/facebookresearch/kernel_bench_verified) (Zhang et al., 2026) re-grades the same problems more strictly, so that numerical shortcuts and input-specific hacks no longer pass:

- **Hidden inputs:** correctness must also hold on hidden inputs of different magnitudes and signs.
- **Stronger baseline:** speed is compared against PyTorch with TF32 Tensor Cores enabled, removing the "free" speedup from simply switching fp32 matmuls to TF32.
- **Withheld inputs:** for four problems that were known to be reward-hacked, the prompt hides the input definitions.

## Adapter Features

- **Pinned upstream sources.** The adapter checks out both upstream repos at fixed commits into `~/.cache/harbor-kernelbench`; change the location with `--source-dir`. Prompts are produced by each benchmark's own prompt builder, called unmodified: the one-shot CUDA template in KernelBench's `prompts.toml`, and KernelBench-Verified's `prompt_generate_custom_cuda_from_prompt_template` together with its `strip_test_config` for the four input-blind problems.
- **Pinned upstream graders.** `tests/grade.py` calls each benchmark's pinned `eval_kernel_against_ref` (carrying only the one-line `_process_input_tensor` integer-tensor fix in `Dockerfile`) with that benchmark's own settings: 5 correctness trials, 100 CUDA-event timing trials, fp32. For KernelBench-Verified, Stage 1 validates `tests/hidden.py` and times the TF32 reference baseline (with the same timer and inputs) in a dedicated worker process that exits to release CUDA memory before Stage 2 evaluates the candidate against the hidden inputs.
- **Separate, offline, privilege-isolated verifier.** `verifier.environment_mode = "separate"` and `verifier.network_mode = "no-network"`, so grading runs offline in a fresh container built from the task image. Only `/workspace/solution.py` is carried over as an artifact. Inside `grade.py`, Stage 2 evaluates candidate code in an unprivileged (`nobody`) child process without write access to `/logs/verifier/` or read access to `/tests/hidden.py`; only the parent writes rewards, classifies post-startup crashes/`sys.exit()` as score `0`, and preserves Stage 1/2 startup failures as infra errors (note that upstream `eval_kernel_against_ref` still executes candidate code inside the Stage 2 Python process alongside its structured eval result and in-memory hidden inputs).
- **Hidden tests and problem bank stay isolated.** KernelBench-Verified's hidden inputs are written to `tests/hidden.py` and are not part of the agent image. The Dockerfile strips everything outside `src/` from `/opt/KernelBench` and `/opt/kbv` so neither the unstripped problem bank (for the four input-blind problems) nor `generate_hidden_inputs.py` is readable in the container. `[agent]` defaults to `network_mode = "no-network"` so Harbor admits only the configured inference host on API-key runs and blocks agents from fetching the upstream repos over the internet.
- **One GPU per trial (Hopper & Blackwell).** `task.toml` declares `gpus = 1` and `gpu_types = ["H100", "H200", "B200", "B300"]` (with `H100` first as the default on cloud backends that pick the first entry), because timing is only meaningful if the kernel has the card to itself. On local Docker (where `count: 1` binds containers to physical GPU 0), keep `n_concurrent_trials: 1`; on cloud GPU backends (e.g. Modal, GKE, Prime) where each trial gets an isolated GPU sandbox, increase concurrency.
- **Rewards** (`/logs/verifier/reward.json`):
  - `reward` = `correct` (0/1), so the oracle scores 1.0.
  - `fast_1` = correct and speedup > 1; its mean over tasks is KernelBench's fast_1.
  - `compiled` (0/1).
  - `speedup` = baseline time / kernel time, or 0 if the solution is incorrect.
  - Full details, including timings, peak memory and compile/runtime errors, go to `/logs/verifier/details.json`.
- **Oracle.** The PyTorch reference itself, renamed `ModelNew`. It shows that the image builds, the reference runs, and the grader accepts a correct answer.

## Generated Task Structure

```
datasets/kernelbench/                          # or datasets/kernelbench-verified/
├── kernelbench-l1-019-relu/
│   ├── task.toml                              # name = "kernelbench/kernelbench-l1-019-relu"
│   ├── instruction.md                         # upstream prompt + agent addendum
│   ├── environment/
│   │   ├── Dockerfile                         # pytorch 2.9.1 / CUDA 13.0 + pinned upstream graders (src/ only)
│   │   ├── reference.py                       # visible reference (input-stripped for blind tasks)
│   │   └── check.py                           # local self-check (absent for blind tasks)
│   ├── solution/
│   │   ├── solve.sh                           # oracle: reference renamed ModelNew
│   │   └── reference.py
│   └── tests/
│       ├── test.sh
│       ├── grade.py                           # calls the upstream grader
│       ├── reference.py                       # grader's copy of the reference
│       └── hidden.py                          # kernelbench-verified only: hidden inputs
```

Adapter code:

```
src/kernelbench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_kernelbench.yaml
├── run_kernelbench-verified.yaml
├── tests/
│   └── test_grader_errors.py
└── src/kernelbench/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/{Dockerfile, check.py}
        ├── solution/solve.sh
        └── tests/{test.sh, grade.py}
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the datasets are published:

```bash
# Oracle (reference solution)
harbor run -d kernelbench/kernelbench
harbor run -d kernelbench/kernelbench-verified

# An agent and model (local Docker: -n 1 to avoid GPU-0 contention; cloud GPU backends: e.g. -n 8)
harbor run -d kernelbench/kernelbench-verified -a codex -m "openai/<model>" -n 1
```

Every trial needs one dedicated NVIDIA GPU. On local Docker, keep `-n 1` (`n_concurrent_trials: 1`) because Docker's `count: 1` reservation binds independent containers to physical GPU 0; on cloud GPU backends with isolated GPU sandboxes (Modal, GKE, Prime), you can scale `-n` up.

### Using Job Configurations

```bash
# From the repository root, after generating the datasets (see Usage)
harbor run -c src/kernelbench/run_kernelbench.yaml
harbor run -c src/kernelbench/run_kernelbench-verified.yaml

# Or point at a locally generated dataset
harbor run -p datasets/kernelbench-verified -a <agent> -m "<model>"
```

### Running Individual Trial

```bash
harbor trial start -p datasets/kernelbench/kernelbench-l1-019-relu
harbor trial start -p datasets/kernelbench/kernelbench-l1-019-relu -a <agent> -m "<model>"
```

## Usage: Create Task Directories

```bash
cd src/kernelbench
uv sync
uv run kernelbench --variant kernelbench          --output-dir ../../datasets/kernelbench
uv run kernelbench --variant kernelbench-verified --output-dir ../../datasets/kernelbench-verified
```

Flags:
- `--output-dir`: where to write tasks (default: `datasets/<variant>`, or `datasets/<variant>-parity` when `--split parity`)
- `--limit`: generate only the first N tasks
- `--overwrite`: regenerate tasks that already exist
- `--task-ids`: only these task IDs or full task directory slugs, e.g. `kernelbench-l1-019` or `kernelbench-l1-019-relu`
- `--variant`: `kernelbench` (default) or `kernelbench-verified`
- `--split`: `full` (default, 249/246 tasks) or `parity` (fixed 30-task stratified subset: 12 L1 / 12 L2 / 6 L3, including all 4 input-blind tasks)
- `--levels`: subset of `1 2 3`
- `--source-dir`: where the pinned upstream repos are checked out

Generation needs `git` and network access to GitHub. It does not need a GPU or torch.

## Comparison with Original Benchmark (Parity)

Upstream KernelBench and KernelBench-Verified are one-shot LLM benchmarks with no built-in CLI agent harness, so parity follows **Scenario 2** in `docs/adapters.mdx`: an original-side fork ([`hqhq1025/KernelBench@caade4a2`](https://github.com/hqhq1025/KernelBench/tree/caade4a2ffe2e044b7b5cd0a2302a816fc2d4c76)) runs the exact same pinned Codex CLI (`@openai/codex@0.179.0`), model (`openai/gpt-6.2-sol`, `reasoning_effort=medium`), task instruction, CUDA 13.0 base image (`pytorch/pytorch:2.9.1-cuda13.0-cudnn9-devel`), per-level timeout, and dedicated NVIDIA H100 80GB HBM3 GPU, then grades `/workspace/solution.py` directly via the pinned upstream evaluator in an offline container.

Parity was evaluated across both variants on the fixed 30-task stratified `--split parity` subset (12 L1 / 12 L2 / 6 L3, pinning all 4 KernelBench-Verified input-blind tasks `L1-90`, `L1-100`, `L3-35`, `L3-47` and sampling the remaining 26 tasks deterministically with `random.Random(42)` from the 246 shared problems), with **2 runs per side per variant** (240 parity trials + 60 oracle trials, **0 exceptions**). Per-task binary rates (`compiled`, `correct`, `fast_1`) are compared as `mean ± sample SEM`; mean speedup is excluded from parity range checks because it is heavy-tailed. Recorded parity limitations: the original-side agent container runs with `--network=host` (vs Harbor's `no-network` allowlist) and without explicit per-container CPU/RAM caps, and `openai/gpt-6.2-sol` is an undated model alias.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| codex@0.179.0 | openai/gpt-6.2-sol | KernelBench `compiled` | 2 | 30 / 249 (12.0%) | 1.0000 ± 0.0000 | 1.0000 ± 0.0000 |
| codex@0.179.0 | openai/gpt-6.2-sol | KernelBench `correct` | 2 | 30 / 249 (12.0%) | 0.9833 ± 0.0167 | 0.9667 ± 0.0000 |
| codex@0.179.0 | openai/gpt-6.2-sol | KernelBench `fast_1` | 2 | 30 / 249 (12.0%) | 0.9000 ± 0.0000 | 0.9000 ± 0.0000 |
| codex@0.179.0 | openai/gpt-6.2-sol | KernelBench-Verified `compiled` | 2 | 30 / 246 (12.2%) | 1.0000 ± 0.0000 | 1.0000 ± 0.0000 |
| codex@0.179.0 | openai/gpt-6.2-sol | KernelBench-Verified `correct` | 2 | 30 / 246 (12.2%) | 1.0000 ± 0.0000 | 1.0000 ± 0.0000 |
| codex@0.179.0 | openai/gpt-6.2-sol | KernelBench-Verified `fast_1` | 2 | 30 / 246 (12.2%) | 0.9333 ± 0.0333 | 0.9500 ± 0.0167 |

Oracle verification:
- Full H100 oracle: **249/249 (`1.0000`)** on `kernelbench` and **246/246 (`1.0000`)** on `kernelbench-verified` (0 exceptions).
- CUDA 13.0 `--split parity` oracle on H100 (Harbor `0.31.0`): **30/30 (`1.0000`)** on `kernelbench` and **30/30 (`1.0000`)** on `kernelbench-verified` (0 exceptions).
- Blackwell `sm_103` (NVIDIA B300/B30Z) smoke check: **16/16** oracle tasks + real `load_inline` CUDA kernels + root→`nobody` isolation checks passed.

Links:
- Original benchmarks: [ScalingIntelligence/KernelBench](https://github.com/ScalingIntelligence/KernelBench) (`423217d`), [facebookresearch/kernel_bench_verified](https://github.com/facebookresearch/kernel_bench_verified) (`3fdf6fe`)
- Original-side parity fork: [hqhq1025/KernelBench (`caade4a2`)](https://github.com/hqhq1025/KernelBench/tree/caade4a2ffe2e044b7b5cd0a2302a816fc2d4c76)
- Adapter PR: [harbor-framework/adapters#111](https://github.com/harbor-framework/adapters/pull/111)
- Dataset PR: [harbor-framework/harbor-datasets#404](https://github.com/harbor-framework/harbor-datasets/pull/404)
- Parity experiments PR: [harborframework/parity-experiments#401](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/401) (pinned public mirror while upstream is above HF's 1M-file limit: [`hqeric/kernelbench-parity-experiments@7b3b4fa4`](https://huggingface.co/datasets/hqeric/kernelbench-parity-experiments/tree/7b3b4fa4404763a583adc372b8d8b61067656409/adapters/kernelbench))

Reproduction (Harbor side):

```bash
cd src/kernelbench
uv run kernelbench --variant kernelbench          --split parity --output-dir ../../datasets/kernelbench-parity
uv run kernelbench --variant kernelbench-verified --split parity --output-dir ../../datasets/kernelbench-verified-parity

harbor run -p ../../datasets/kernelbench-parity          -a codex -m "openai/gpt-6.2-sol" --ak version=0.179.0 --ak reasoning_effort=medium -n 1
harbor run -p ../../datasets/kernelbench-verified-parity -a codex -m "openai/gpt-6.2-sol" --ak version=0.179.0 --ak reasoning_effort=medium -n 1
```

Reproduction (Original side):

```bash
git clone -b harbor-parity https://github.com/hqhq1025/KernelBench.git
cd KernelBench
# See harbor_parity/README.md for image build and multi-GPU flags
python3 harbor_parity/original_parity_runner.py \
  --dataset-dir /path/to/datasets/kernelbench-verified-parity \
  --variant kernelbench-verified \
  --model gpt-6.2-sol \
  --reasoning-effort medium \
  --output-dir ./runs/kbv-run1
```

## Notes & Caveats

- **Upstream bug, patched in the image.** In both repos, `_process_input_tensor` casts every input tensor to the eval precision. This turns int64 class labels into floats, so problems with integer inputs (e.g. L1-95 CrossEntropyLoss) fail even for the reference. The Dockerfile patches the line so that only floating-point tensors are cast, and the TF32 baseline in `grade.py` casts the same way. Without the patch, the oracle cannot reach 100%. The KernelBench bug is reported as [ScalingIntelligence/KernelBench#151](https://github.com/ScalingIntelligence/KernelBench/issues/151), with open fixes in #152 and #185. KernelBench-Verified carries the same code (`src/eval.py`).
- **Excluded tasks.** L2-66 is excluded from both datasets (training-mode dropout, unscoreable). L2-23/80/83 are excluded from `kernelbench-verified` only, following its leaderboard. `kernelbench` keeps them for fidelity to the original, but they are degenerate: the output is constant zero, so returning zeros is "correct" and arbitrarily fast. L2-80 has been seen at more than 500× speedup.
- **Prompt addendum.** Both upstream prompts are kept verbatim. The appended agent section (output path, `check.py`, hardware, and for KernelBench-Verified a note that grading uses hidden inputs and a TF32 baseline) is a prompt modification and is applied identically on the original side for parity.
- **Agent environment.** Agents run with `[agent].network_mode = "no-network"` (Harbor automatically allows the configured model API host on API-key runs; for OAuth/subscription CLI auth such as Codex `auth.json`, pass `--allow-agent-host chatgpt.com`), one GPU, 16 CPUs, 256 GB RAM, and a 60-minute limit (90 minutes for L3). L1-45 materializes a 16 GB input, so lower memory limits kill the reference.
- **Timing noise.** Speedups come from 100 CUDA-event trials on a dedicated GPU. Across two full oracle runs on H100, the oracle's speedup (ideally 1.0) had a median of 1.00 and a 5th percentile of 0.98. On `kernelbench-verified`, the oracle (fp32 PyTorch) is slower than the TF32 baseline on matmul- and conv-heavy problems; that is expected and does not affect its `reward` (= correct).
- **Model refusals.** Claude Code with Claude Opus 5.5 / Sonnet 5.5 refused about a third of the tasks under the provider's usage-policy classifier (`AgentSafetyRefusalError`), including plain matmul problems. This is a property of the model, not of the tasks; it should be considered when choosing a parity model.
- **Hardware.** The task image uses `pytorch/pytorch:2.9.1-cuda13.0-cudnn9-devel` (supporting both Hopper `sm_90` — H100/H200 — and Blackwell `sm_100`/`sm_103` — B200/B300; requires NVIDIA host driver R580+ or CUDA 13 forward compatibility), and `task.toml` declares `gpu_types = ["H100", "H200", "B200", "B300"]`. The instruction asks the agent to inspect the attached GPU via `nvidia-smi` / `torch.cuda.get_device_capability()`. Kernels are compiled for whatever GPU is present, and timings/speedups (including parity runs) are only comparable on the same GPU model.

## Installation / Prerequisites

- Docker with the NVIDIA Container Toolkit and at least one NVIDIA GPU (≥80 GB VRAM recommended, e.g. H100/H200/B200/B300; NVIDIA host driver R580+ for CUDA 13.0)
- Harbor CLI (`uv tool install harbor`)
- `git` and network access for task generation and image builds (pip, GitHub)
- The first image build pulls `pytorch/pytorch:2.9.1-cuda13.0-cudnn9-devel`. All tasks share every layer except the final `COPY`.

```bash
cd src/kernelbench
uv sync
```

## Troubleshooting

- **`could not select device driver "nvidia"`:** the NVIDIA Container Toolkit is missing, or Docker is not configured to use it.
- **Verifier killed with no reward:** the container hit its memory limit. Keep `memory_mb = 262144` (L1-45 needs a 16 GB input).
- **`eval returned None`:** the upstream grader could not take its compile lock; `grade.py` exits non-zero without publishing a zero reward so it is preserved as an infrastructure failure. Re-run the trial.
- **GPU-0 contention on local Docker:** keep `n_concurrent_trials: 1` when running locally with Docker. Use a cloud GPU backend for multi-trial parallelism.

## Citation

```bibtex
@misc{ouyang2025kernelbenchllmswriteefficient,
      title={KernelBench: Can LLMs Write Efficient GPU Kernels?},
      author={Anne Ouyang and Simon Guo and Simran Arora and Alex L. Zhang and William Hu and Christopher Ré and Azalia Mirhoseini},
      year={2025},
      eprint={2502.10517},
      archivePrefix={arXiv},
      primaryClass={cs.LG},
      url={https://arxiv.org/abs/2502.10517},
}

@article{zhang2026kernelbenchverified,
  title={KernelBench-Verified: Do LLM-Generated Kernels Actually Beat PyTorch?},
  author={Zhang, Yunxiang and Yu, Ping and Wang, Jianyu and Fan, Max (Xiangjun) and Reed, Julian and Mirhoseini, Azalia and Su, Will},
  journal={arXiv preprint},
  year={2026}
}
```

## Authors & Contributions

This adapter is developed and maintained by [haoqingwang](mailto:1506751656@qq.com). It builds on the earlier KernelBench adapter work by Simon Guo in [harbor-framework/harbor#999](https://github.com/harbor-framework/harbor/pull/999).

**Issues and Contributions:**
- Submit Issues and Pull Requests to [harbor-framework/adapters](https://github.com/harbor-framework/adapters)
