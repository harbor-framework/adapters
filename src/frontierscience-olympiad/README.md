# FrontierScience-Olympiad

## Overview
This adapter converts the 100 public Olympiad test questions into Harbor tasks. It does not include the Research split. The metric is mean binary accuracy, one vote per question.

## What is FrontierScience-Olympiad?
[FrontierScience](https://huggingface.co/datasets/openai/frontierscience) is an OpenAI science benchmark. The Olympiad split contains 50 physics, 40 chemistry and 10 biology problems with short reference answers. See the [paper](https://arxiv.org/abs/2601.21165) for the original evaluation.

## Adapter Features
Harbor runs its native Claude Code agent. The independent Inspect implementation reads the pinned JSONL, not generated Harbor tasks. It adapts the [Inspect Evals fork](https://github.com/sakura657/inspect_evals/tree/29cd2c6/src/inspect_evals/frontierscience/parity) under its [MIT license](parity/original/LICENSE) for the Olympiad prompt and binary scorer. The exact local implementation is in [parity/task.py](parity/task.py) and [parity/original](parity/original). The fork alone does not reproduce this adaptation.

## Generated Task Structure
Each task has `task.toml`, `instruction.md`, `environment/Dockerfile`, an Oracle in `solution/`, and a separate `tests/` verifier with its own Dockerfile, `test.sh`, `grade.py`, prompt and sample. Only `/workspace/answer.md` is exported for grading. An empty submission scores zero without a judge call. The verifier grades the raw question, reference and submitted answer using Inspect's `model_graded_fact` and writes a binary reward to `/logs/verifier/reward.txt`.

## Run Evaluation / Harness
The proposed dataset is `openai/frontierscience-olympiad`. Registry access (`harbor run -d openai/frontierscience-olympiad -a oracle`) requires publication. For local runs, generate the directory below first. Set `JUDGE_BASE_URL` and `JUDGE_API_KEY` in the host environment for the separate judge. The NOP control needs no live credentials.

```bash
JUDGE_MODEL=unused JUDGE_API_KEY=unused JUDGE_BASE_URL=http://127.0.0.1:1/v1 harbor run -p datasets/frontierscience-olympiad -a nop
harbor run -p datasets/frontierscience-olympiad -a oracle
```

## Usage: Create Task Directories
From this directory:

```bash
uv run frontierscience-olympiad --output-dir datasets/frontierscience-olympiad
```

Use `--source /path/to/olympiad/test.jsonl` for offline input. Both paths verify the pinned checksum. `--task-ids` accepts Inspect IDs or task directory names; `--limit` applies after filtering. Use `--overwrite` only for previously generated tasks. The default Dockerfiles build from a public, digest-pinned Python base. `--prebuilt` selects the paired experiment's local images and is set by `parity/run.sh`.

## Comparison with Original Benchmark (Parity)
The original column denotes the local Inspect adaptation, not a score from the paper. Values are accuracy in percentage points (mean ± sample SEM), on all 100 tasks.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| claude-code@2.1.352 | DeepSeek-V4.1-Flash-1214 | Accuracy (%) | 3 | 100 (100%) | 77.00 ± 0.00 | 76.33 ± 1.86 |

Inspect: 77, 77, 77. Harbor: 75, 80, 74. The ranges overlap. Of 300 paired decisions, 217 were correct on both sides, 57 incorrect on both, 14 correct only on Inspect and 12 only on Harbor. See [the experiment record](parity_experiment.json) and [reproduction instructions](PARITY.md) for the environment, pilot and run order. After preparing the pinned inputs, images and credentials as described there:

```bash
parity/run.sh full prepare
for i in 1 2 3; do
  parity/run.sh full inspect "$i" || exit 1
  parity/run.sh full harbor "$i" || exit 1
  python parity/report.py "$FSO_RUNS" full "$i" || exit 1
done
```

## Notes & Caveats
- No upstream problem was patched or excluded. Both agents receive the same file-output and no-internet appendix. WebSearch and WebFetch are disabled; this is not network isolation. Both endpoints need to be reachable from their respective sandboxes.
- The self-hosted solver and OpenAI-compatible judge compare harnesses under matched conditions. They do not replicate the paper's model stack. The experiment used preinstalled dependencies on both sides, and staggered, overlapping full pairs after the pilot.
- Harbor round 1 recorded one `OutputTokenExceededError`. The answer was missing and the independent verifier returned a valid zero. No trial was replaced. The report lists counted exceptions and rejects invalid or incomplete pairs.
- Full controls: Oracle 100/100, NOP 0/100. These test scoring, not agent accuracy. The public build recipe and the offline parity recipe differ in installation, not the question, answer, grader or timeout.
- Preserve the [upstream license and no-training notice](https://huggingface.co/datasets/openai/frontierscience/blob/main/README.md). Do not include benchmark data in training corpora.

## Installation / Prerequisites
Generation needs Python 3.11+ and uv. For parity use Linux x86-64, Python 3.13, Docker with Compose and BuildKit, `harbor==0.29.0`, `inspect-ai==0.3.298`, `openai==3.76.1` and a licensed Claude Code 2.1.352 executable. See [PARITY.md](PARITY.md) for image builds and endpoint settings.

## Troubleshooting
If preparation fails, check the JSONL checksum and use a fresh `FSO_RUNS`. Missing local images mean the build must be run on the Docker daemon used for that arm. A missing or invalid reward is not a wrong answer: check the verifier logs and judge connectivity before reporting results. Keep logs and environment files private.

## Citation
[OpenAI FrontierScience](https://arxiv.org/abs/2601.21165). The grading template is adapted from [Inspect Evals](https://github.com/UKGovernmentBEIS/inspect_evals/tree/main/src/inspect_evals/frontierscience).

```bibtex
@misc{frontierscience, author={{OpenAI}}, title={FrontierScience}, year={2026}, eprint={2601.21165}, archivePrefix={arXiv}}
```

## Authors & Contributions
OpenAI created the benchmark. Inspect Evals and the linked fork supplied the reference harness and Claude Code integration. Haochen Zhao adapted Olympiad to Harbor and ran the paired evaluation.

## Full parity cost

The six runs covered 600 trials and 1,467 successful solver HTTP responses. The 32 H20 GPUs were allocated for 2,322 seconds (20.64 GPU-hours), including 2,261 seconds of inference (20.10 GPU-hours). This measures allocation time, not GPU utilization. The estimated compute and grading cost is 20.64 times the hourly rate per H20 plus judge charges. Neither rate nor the billed total was available, so USD cost remains unknown. Setup, the pilot and controls are excluded.

Set `JUDGE_MODEL` to the model ID without a provider prefix. Use the same OpenAI-compatible model on both sides. The original judge deployment is undisclosed, so scores may vary.
