# VisSearch-Bench → Harbor Adapter

## Overview

This adapter converts the complete public English test release of [VisSearch-Bench](https://github.com/antins-labs/VisSearch-Bench-v1) into Harbor tasks. The release contains 204 human-authored multimodal search questions across five families and seven primary domains. The dataset revision is pinned to `a01927d6a0aa03552b607fd1f8b55558b2a84834`. Its Parquet file is about 400 MB and contains 190 input images. The paper is [VisSearch-Bench: Evaluating Long Horizon Visual Search in Multimodal Agents](https://arxiv.org/abs/2611.04894).

The paper reports that the strongest tested ReAct system fully answered 26.47% of the 204 tasks. The adapter retains the official binary `accuracy` metric and continuous `process_score` metric, which uses the released row-matching F1 rubric. Both are emitted as Harbor numeric rewards. Source images, answer references, rubrics, and deterministic oracle answers are included with each task.

The parity split is a deterministic stratified sample of three tasks from each search family, 15 tasks total. It exists for parity experiments only. The published dataset remains the complete 204-task release.

## What is VisSearch-Bench?

VisSearch-Bench evaluates whether multimodal agents can maintain visual evidence and answer compound questions involving image inspection, retrieval, and multi-step visual search. The official release includes initial images, reference answers, detailed gold trajectories, per-task rubrics, and code for Direct Answer, five-tool ReAct inference, and scoring. This adapter targets the official ReAct setup for parity and keeps standard Harbor agents available for general runs.

## Adapter Features

- Downloads the pinned English Parquet release from Hugging Face and rejects unexpected task counts.
- Generates all 204 Harbor task directories with stable task names and embeds all 190 initial images.
- Preserves the original question, reference answer, and both scoring rubrics.
- Includes deterministic reference-answer oracle scripts for every task.
- Ports the official evaluation utilities and implements separate `accuracy` and `process_score` Harbor rewards.
- Includes a Harbor-side wrapper for the upstream five-tool ReAct agent, including visual search, page reading, image search, cropping, and reverse-image search.
- Provides a 15-task, category-stratified `--split parity` sample.

## Generated Task Structure

```text
vissearch-bench/
└── vissearch-bench-{id}/
    ├── task.toml
    ├── instruction.md
    ├── images/                       # Initial images from the release
    ├── environment/Dockerfile
    ├── solution/solve.sh
    └── tests/
        ├── test.sh
        ├── verify.py
        ├── reference.json            # Hidden answer and scoring resources
        ├── profile.json
        ├── judge-profile.json
        └── vissearch_bench/           # Pinned upstream inference and evaluation code
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset has been published and registered, run the complete release:

```bash
harbor run -d antins-labs/vissearch-bench
harbor run -d antins-labs/vissearch-bench -a <agent> -m <model>
```

### Using Job Configurations

For local development before registration, run the full task set with the reference configuration:

```bash
harbor run -c src/vissearch-bench/run_vissearch-bench.yaml --env-file src/vissearch-bench/.env
harbor run -p datasets/vissearch-bench-publish-ready -a <agent> -m <model>
```

### Running Individual Trials

```bash
harbor trial start -p datasets/vissearch-bench-publish-ready/vissearch-bench-168 -a oracle
```

## Usage: Create Task Directories

From the adapter project directory, run:

```bash
cd src/vissearch-bench
uv sync
uv run vissearch-bench --output-dir ../../datasets/vissearch-bench-publish-ready
```

The first generation downloads the fixed 399 MB upstream Parquet file to `.cache/vissearch-bench-test.parquet`. You can supply `--data-path` to use an existing local copy. The adapter accepts `--limit`, `--task-ids`, `--overwrite`, and `--split full|parity`. Existing task directories are skipped by default and are never removed or replaced.

For the 15-task parity sample, use:

```bash
uv run vissearch-bench --split parity --agent-profile react --output-dir ../../datasets/vissearch-bench-parity-ready
```

## Comparison with Original Benchmark (Parity)

Parity has **not yet been run**. Before any model calls or paid search requests, the Harbor-Index team must confirm the model, agent versions, number of trials, and API/Daytona setup. The proposed plan is 15 tasks selected as the first three records in each of the five published search families, with at least two runs per side and three preferred. Compare the same model and generation settings on the official upstream ReAct runner and the Harbor-side `VisSearchReActAgent`. Use the upstream inference command and identical tool limits on both sides. Report `accuracy` and `process_score` as mean ± sample SEM for each side. The run ranges must overlap for both metrics.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| Pending team agreement | Pending team agreement | accuracy | Not run | 15 (parity subset) | Not run | Not run |
| Pending team agreement | Pending team agreement | process_score | Not run | 15 (parity subset) | Not run | Not run |

The authoritative raw results will be recorded in `parity_experiment.json` after the approved experiments. The upstream harness needs OpenAI-compatible model access, `SERPER_API_KEY`, and `SERPAPI_KEY`. The benchmark team’s documented parity process provides API and Daytona credentials after coordination.

Reproduce the original-side inference with the upstream repository and a pinned model profile:

```bash
python -m vissearch_bench.vendor.vissearch_bench.inference --method react --config configs/openai.json --output outputs/parity --limit 15 --cache-dir .cache/parity
python -m vissearch_bench.vendor.vissearch_bench.evaluate --config configs/judge.json --predictions outputs/parity/predictions.jsonl --output outputs/parity-scores --limit 15 --cache-dir .cache/parity
```

For this adapter's deterministic parity sample, use the same 15 upstream IDs on both sides: `15,20,43,46,49,72,75,100,113,116,126,168,172,175,176`. From the repository root, the original-side commands with this adapter's pinned runner are:

```bash
uv run --project src/vissearch-bench python -m vissearch_bench.vendor.vissearch_bench.inference --method react --config src/vissearch-bench/parity-model-profile.json --output outputs/vissearch-original --ids 15,20,43,46,49,72,75,100,113,116,126,168,172,175,176 --cache-dir .cache/vissearch-parity
uv run --project src/vissearch-bench python -m vissearch_bench.vendor.vissearch_bench.evaluate --config src/vissearch-bench/parity-judge-profile.json --predictions outputs/vissearch-original/predictions.jsonl --output outputs/vissearch-original-scores --ids 15,20,43,46,49,72,75,100,113,116,126,168,172,175,176 --cache-dir .cache/vissearch-parity
```

On Windows PowerShell, set the agent module path and pass model and search credentials through a private environment file using Harbor's `--env-file` option. Define `VISSEARCH_MODEL`, `VISSEARCH_JUDGE_MODEL`, `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `SERPER_API_KEY`, and `SERPAPI_KEY` there.

```powershell
$env:PYTHONPATH = "src/vissearch-bench/src"
harbor run -p datasets/vissearch-bench-parity-ready -a vissearch_bench.vissearch_parity_agent:VisSearchReActAgent -m <exact-model-id> --env-file <path-to-private-env-file>
```

Run the equivalent Harbor-side job with the same pinned model and tools after the parity plan is approved:

```bash
harbor run -p datasets/vissearch-bench-parity-ready -a vissearch_bench.vissearch_parity_agent:VisSearchReActAgent -m <exact-model-id> --env-file <path-to-private-env-file>
```

## Notes & Caveats

- This adapter translates the complete English `test` split. It does not include non-English records or change benchmark scoring.
- The official images and hidden references are copied into task data. The Harbor image build must keep `tests/` out of the agent-visible workspace. Only `images/` and the task instruction may be visible to the agent.
- The oracle supplies the released reference answer. Because accuracy is graded by the official LLM rubric, a perfect oracle run still requires judge API credentials and a perfect binary accuracy score.
- Search-family parity requires paid third-party search services. Direct-answer runs avoid the search services but do not reproduce the benchmark’s strongest reported setting.
- This task package uses the official row-matching process rubric, with the original table requirement called out in the user-facing instructions.
- Parity outcomes, known bugs, and any adjustments will be recorded here after the agreed experiments.

## Installation / Prerequisites

- Python 3.12 or newer and `uv` for adapter development.
- Harbor installed and working.
- Docker for standard task execution.
- Model API credentials for judging. ReAct parity additionally needs Serper and SerpApi credentials. Copy `.env.example` to `.env`, fill in the team-approved values, and keep the private `.env` file out of commits.
- The public dataset can be downloaded without authentication.

```bash
cd src/vissearch-bench
uv sync
```

## Troubleshooting

- **Dataset download fails:** download the pinned Parquet file manually and pass its path through `--data-path`.
- **Task already exists:** choose a clean output directory or retain the existing generated task. The adapter never replaces an existing task directory.
- **ReAct tools report missing credentials:** configure `SERPER_API_KEY` and `SERPAPI_KEY` for both the original and Harbor-side runs.
- **Judge request fails:** set an OpenAI-compatible `OPENAI_API_KEY` and a valid `VISSEARCH_JUDGE_MODEL` for verifier runs.
- **Parity ranges do not overlap:** inspect task-level model output, judge output, tool traces, prompts, timeouts, and model/tool versions before rerunning.

## Citation

```bibtex
@article{wu2026vissearchbench,
  title={VisSearch-Bench: Evaluating Long Horizon Visual Search in Multimodal Agents},
  author={Wu, ZhengXian and Nie, Qianhao and Chen, Zhuohong and others},
  journal={arXiv preprint arXiv:2611.04894},
  year={2026}
}
```

## Authors & Contributions

The original benchmark authors are credited in each generated task. Adapter contributor: Yuexi Pan (242panjose@gmail.com). The adapter source lives in `src/vissearch-bench/`.
