# SciCode-Verified Harbor Adapter

## Overview

SciCode-Verified is a human-verified, corrected benchmark for scientific coding and scientific reasoning in Python. It evaluates agents and language models on complex multi-step scientific computing problems spanning physics, chemistry, materials science, mathematics, and biology.

Key characteristics:
- **Benchmark Scale:** 64 main problems containing 290 total sub-steps (287 scored sub-steps, with 3 official skip steps: 13.6, 62.1, and 76.3 whose reference code is injected for later steps).
- **Domain & Language:** Python scientific computing using NumPy, SciPy, SymPy, and Matplotlib against numerical test targets stored in an HDF5 dataset.
- **Provenance & Licensing:** Developed by the SciCode-Verified team ([arXiv:2608.04975](https://arxiv.org/abs/2608.04975), [GitHub](https://github.com/flyingwagner/scicode-verified)). Released under the Apache-2.0 license.
- **Key Differences from Upstream SciCode:** The original `scicode` benchmark test split contains 65 problems with `ground_truth_code=None` and numerous flawed test assertions and frozen numeric targets. SciCode-Verified systematically repaired 262 verified defects across 63 of 64 problems. Furthermore, this Harbor adapter provides 20 authored reference oracle solutions; the other 44 of 64 tasks do not have authored oracles.
- **Task Selection:** Problem 2 is excluded upstream in the v2 release; exactly 64 problems are generated in the canonical order pinned by `manifest.json`.

## What is SciCode-Verified?

[SciCode-Verified](https://github.com/flyingwagner/scicode-verified) is an independent, human-in-the-loop audit and correction of the [SciCode](https://github.com/scicode-bench/SciCode) test benchmark. SciCode tasks require implementing mathematical equations and physical simulations sequentially across sub-steps, where later steps depend on earlier functions. Because errors in early steps propagate downstream, flawed frozen targets or ambiguous problem specifications in the original benchmark led to widespread false rejections of valid code.

SciCode-Verified repaired these defects, updated test assertions, normalized target representations, and instituted a dual-environment multi-version OR grading harness. This Harbor adapter bridges the verified benchmark into Harbor's execution environment.

## Adapter Features

- **Dual-Environment OR Verifier:** Emulates upstream `eval_clean` by evaluating each sub-step under both a 2024 Python environment (NumPy 1.26.4 / SciPy 1.13.1) and a 2025 Python environment (NumPy 2.4.6 / SciPy 1.17.1). A sub-step passes if either environment exits 0, ensuring robustness against API deprecations and subtle numeric drift.
- **True Oracle Solutions:** Ships 20 authored reference oracle solutions (covering 63 scored sub-steps). This oracle subset is not a full 64-task validation.
- **Automated Checksum Verification:** Verifies the MD5 hashes of `problems_test.jsonl` and `test_data_cleaned.h5` against `manifest.json` before grading.
- **Host Bind-Mounting of Large Data:** The ~1.1 GB HDF5 test dataset is bind-mounted read-only into the separate verifier only via `$HARBOR_SCICODE_VERIFIED_TEST_DATA_PATH`, avoiding baking large binary artifacts into Docker container images.
- **Skip Step Handling:** Injects gold reference code for official skip steps (13.6, 62.1, 76.3) so agents and subsequent steps have access to dependent functions without penalizing scores.
- **Flexible Splits:** Supports `--split full` (all 64 problems) and `--split oracle` / `--split parity` (the 20 problems with verified oracle solutions).

## Generated Task Structure

The adapter generates self-contained Harbor tasks following the standard task structure:

```text
datasets/scicode-verified/
└── scicode-verified-{problem_id}/
    ├── task.toml                 # Task configuration, metadata, resource limits
    ├── instruction.md            # Problem description, dependencies, function signatures
    ├── environment/
    │   └── Dockerfile            # Agent environment; no tests or test data mount
    ├── solution/
    │   └── solve.sh              # Oracle reference solution script
    └── tests/
        ├── Dockerfile            # Bundles the verifier tests
        ├── docker-compose.yaml   # Verifier-only read-only HDF5 mount
        ├── test.sh               # Entrypoint test runner
        ├── test_outputs.py       # Dual-environment OR grading verifier
        ├── problem_data.json     # Sub-step specifications and test cases
        ├── manifest.json         # Checksum manifest
        ├── problems_test.jsonl   # Benchmark problem metadata
        ├── scicode_utils.py      # HDF5 loading utilities
        └── scicode/              # Compatibility support package
```

The adapter itself is structured as a standard uv Python package:

```text
src/scicode-verified/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json    # No matched-agent results recorded yet
├── historical_oracle_runs.json
├── pyproject.toml
├── run_scicode-verified.yaml
├── run_scicode-verified_oracle.yaml
├── oracles/
│   ├── 5/solution.py
│   ├── 8/solution.py
│   └── ... (20 authored oracle solutions)
└── src/scicode_verified/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/
        │   └── Dockerfile
        ├── solution/
        │   └── solve.sh
        └── tests/
            ├── test.sh
            └── test_outputs.py
```

## Run Evaluation / Harness

### Running with Datasets Registry

The regenerated dataset has not been accepted into the registry. Use the local
commands below until the registered revision and supported verifier environments
are confirmed.

### Using Job Configurations

To run locally prepared tasks using the included job configuration files:

```bash
# Export the path to the verified test data HDF5 file
export HARBOR_SCICODE_VERIFIED_TEST_DATA_PATH=/path/to/scicode-verified/scicode_verified/test_data_cleaned.h5

# Run the 20 oracle tasks with the oracle agent
uv run harbor run -c src/scicode-verified/run_scicode-verified_oracle.yaml

# Run the full benchmark (64 tasks) with a chosen agent
uv run harbor run -c src/scicode-verified/run_scicode-verified.yaml -a claude-code -m "anthropic/claude-haiku-4-5"

# Run against a local task directory directly
uv run harbor run -p datasets/scicode-verified -a oracle
```

### Running Individual Trial

For debugging or evaluating a single problem:

```bash
export HARBOR_SCICODE_VERIFIED_TEST_DATA_PATH=/path/to/scicode-verified/scicode_verified/test_data_cleaned.h5

# Run oracle on problem 5
uv run harbor trial start -p datasets/scicode-verified/scicode-verified-5 -a oracle

# Run with an LLM agent
uv run harbor trial start -p datasets/scicode-verified/scicode-verified-5 -a claude-code -m "anthropic/claude-haiku-4-5"
```

## Usage: Create Task Directories

To generate the task directories locally:

```bash
cd src/scicode-verified
uv run scicode-verified --output-dir ../../datasets/scicode-verified
```

Available flags:
- `--output-dir` — Output directory for generated tasks (defaults to `datasets/scicode-verified` at repo root).
- `--benchmark-dir` — Path to the SciCode-Verified clone (defaults to `$HARBOR_SCICODE_VERIFIED_BENCHMARK_DIR` or sibling directory `../scicode-verified`).
- `--split` — Split to generate: `full` (all 64 problems, default), or `oracle`/`parity` (the 20 problems with verified oracle solutions).
- `--require-oracle` — Fail generation if an authored oracle solution does not exist for any selected task.
- `--limit` — Generate only the first N tasks.
- `--overwrite` — Overwrite existing tasks in the output directory.
- `--task-ids` — Generate only specific problem IDs (e.g. `--task-ids 5 8 11`).

## Comparison with Original Benchmark (Parity)

Matched independent agent/model parity has not been run. The historical 20-task
authored-oracle comparison involved reference solutions only (not independent
agent runs), predates the separate verifier, and is not current validation.
The other 44 tasks have no authored oracle. The 20/64 result must not be treated
as a full-set oracle or a representative matched-agent cohort.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| Not run | Not agreed | Pending protocol | 0 | Not agreed | Not measured | Not measured |

### Reproduction Commands

To run the same oracle subset on the Harbor adapter side:

```bash
# 1. Ensure the HDF5 test dataset path is exported
export HARBOR_SCICODE_VERIFIED_TEST_DATA_PATH="/path/to/scicode-verified/scicode_verified/test_data_cleaned.h5"

# 2. Generate the parity task set
cd src/scicode-verified
uv run scicode-verified --split parity --output-dir ../../datasets/scicode-verified --overwrite
cd ../..

# 3. Execute historical-scope oracle validation in Harbor
uv run harbor run -c src/scicode-verified/run_scicode-verified_oracle.yaml
```

The separate-verifier migration has not rerun the 20 authored oracles. Before
collecting comparable upstream results, agree the exact source/data revision,
background condition, aggregation, agent, model and trial plan with Harbor.

## Notes & Caveats

1. **Test Data Bind Mount:** `test_data_cleaned.h5` (~1.1 GB) is not baked into the Docker image. You must export `HARBOR_SCICODE_VERIFIED_TEST_DATA_PATH` pointing to your local copy before starting trials or runs. The verifier receives the agent’s /app/solution.py through Harbor artifact transfer; tests and HDF5 are not present in the agent environment. The scoring process inside the verifier still executes submitted Python; this separation does not itself prove protection against a submission tampering with in-process grading.
2. **Dual-Environment Docker Image:** The Docker environment builds two isolated virtual environments (`/opt/scicode-verified/envs/2024` and `/opt/scicode-verified/envs/2025`). The initial Docker image build requires ~5-10 minutes depending on network bandwidth and is subsequently cached.
3. **Excluded Tasks:** Upstream SciCode-Verified v2 excluded Problem 2 due to irremediable specification issues, leaving exactly 64 problems.
4. **Skip Steps:** Problems 13, 62, and 76 have official skip steps (13.6, 62.1, 76.3). These steps are not scored; their gold implementation is injected into the evaluation script so downstream steps execute successfully.
5. **Solution File Contract:** Agents implement all functions in a single `/app/solution.py`; upstream requests one step at a time and evaluates its cumulative prefix. The adapter exposes step background text; that condition needs to be matched and recorded separately for parity. The verifier currently requires an explicit success signal in addition to the subprocess exit status.
6. **Deployment Limits:** Only local Docker bind mounting has been exercised; cloud support is not established. The 20-task `--split parity` alias is historical and does not identify an agreed independent-agent comparison.

## Installation / Prerequisites

Prerequisites:
- Docker Desktop or Docker Engine installed and running.
- Python 3.11+ and `uv` package manager installed.
- Harbor repository cloned.

Setup:
```bash
# Sync dependencies in the adapter directory
cd src/scicode-verified
uv sync

# The historical v2 reference and data must be used together.
git clone https://github.com/flyingwagner/scicode-verified.git /absolute/path/to/scicode-verified
git -C /absolute/path/to/scicode-verified checkout f9b1b421ec06977f8412eda5fae47d843deb1046
export HARBOR_SCICODE_VERIFIED_BENCHMARK_DIR=/absolute/path/to/scicode-verified

# Set environment variable pointing to the cleaned test dataset
export HARBOR_SCICODE_VERIFIED_TEST_DATA_PATH="/absolute/path/to/scicode-verified/scicode_verified/test_data_cleaned.h5"
```

The historical GitHub `data` release contains v2 HDF5 targets
(`2b41a7df40ddc23ce651ec05b8ecb6f8`); the generator verifies them against the
pinned v2 manifest and can fetch them when not available locally. Do not pair
these targets with the v2.2 manifest or evaluator.

## Troubleshooting

- **Error: `HARBOR_SCICODE_VERIFIED_TEST_DATA_PATH: parameter not set`**:
  Ensure you export the environment variable in your shell before running `harbor trial` or `harbor run`.
- **Docker Base Image Pull Timeout**:
  If pulling `python:3.11-slim` fails due to network restrictions or proxy issues, pull from an alternate mirror (e.g. `public.ecr.aws/docker/library/python:3.11-slim`) and re-tag it as `python:3.11-slim`.
- **Verifier Timeout on Long Computations**:
  Some scientific simulation steps involve numeric integration or Monte Carlo loops that take up to 2-3 minutes. The current 5400 s verifier timeout can be shorter than the worst case for multiple sub-steps and environments; timeout is not parity evidence.
- **Reward File Verification**:
  The grading harness writes reward metrics to both `/logs/verifier/reward.json` and `/logs/verifier/reward.txt`. With valid verifier inputs, an absent submission is scored 0.0. A missing or mismatched data artifact, unavailable grading environment, or verifier crash is an error with no reward.

## Citation

```bibtex
@article{hu2026scicodeverified,
  title={{SciCode-Verified}: How Benchmark Defects Underestimated the Scientific-Coding Ability of Language Models},
  author={Hu, Sihan and Huang, Lyuhan and Deng, Youjin and Chen, Kun},
  journal={arXiv preprint arXiv:2608.04975},
  year={2026},
  url={https://arxiv.org/abs/2608.04975}
}

@article{tian2024scicode,
  title={SciCode: A Research-Level Benchmark for Scientific Code Generation},
  author={Tian, Minyang and Gao, Luyu and Zhang, Shizhuo Dylan and Chen, Shian and Wang, Cunxiang and Bruna, Joan and Chen, Yixin and Han, Song},
  journal={arXiv preprint arXiv:2407.02299},
  year={2024},
  url={https://arxiv.org/abs/2407.02299}
}
```

## Authors & Contributions

This adapter was developed and is maintained by [Chengfeng Zhou](mailto:joe1chief1993@gmail.com) in collaboration with the Harbor team.
