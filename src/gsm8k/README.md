# GSM8K for Harbor

[Reproduce the paired results](REPRODUCE.md) · `gsm8k-answer-replay@1.0.0` · [Evidence index](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/389)

## Overview

Generate Harbor tasks from OpenAI's original GSM8K train and test splits with fixed source and image revisions.

## What is GSM8K?

GSM8K is a set of English grade-school math problems. The source contains 7,473 train and 1,319 test examples. [OpenAI dataset source](https://github.com/openai/grade-school-math/tree/3101c7d5072418e28b9008a6636bde82a006892c)

## Adapter Features

- Preserve the original question, source row, and gold answer.
- Run standard CLI agents on a digest-pinned Debian Python image with network access. The verifier stays separate and offline.
- Build a dataset manifest with Harbor Registry names and content digests.

## Generated Task Structure

Each task includes `task.toml`, `instruction.md`, `environment/Dockerfile`, `solution/solve.sh`, and `tests/`. The dataset directory includes `dataset.toml` and a source manifest.

## Usage: Create Task Directories

The CLI uses `Gsm8kAdapter.run()`. From the repository root the default is `datasets/gsm8k-test` for test or parity and `datasets/gsm8k-train` for train. Give parity a fresh output directory to keep it separate from the full test split.

From this adapter directory, run

```bash
uv run gsm8k --output-dir ../../datasets/gsm8k-test
uv run gsm8k --split train --output-dir ../../datasets/gsm8k-train
```

Use `--source` for a local copy of the pinned input. Use `--limit` or `--task-ids` for a deterministic subset. `--split parity` selects 132 test IDs ranked by SHA-256 of `gsm8k-parity-v1:<task-id>` and emits them in source order. `--task-ids` overrides this panel. The historical full-test comparison remains separate. Use `--overwrite` to replace an existing adapter output.

## Run Evaluation / Harness

The proposed Registry identifiers are `gsm8k/gsm8k-test` and `gsm8k/gsm8k-train`. Registry commands become available after publication.

From the repository root, run `uv run --project src/gsm8k --locked harbor run -c src/gsm8k/run_gsm8k.yaml` against the generated test tasks. For train, use `uv run --project src/gsm8k --locked harbor run --path datasets/gsm8k-train --agent oracle --env docker`.

Both `@parity` and `@v1.0` use the dataset ID `gsm8k/gsm8k-test`. [Registry submission #393](https://github.com/harbor-framework/harbor-datasets/pull/393) is pending publication.

## Comparison with Original Benchmark (Parity)

Both sides independently sampled one response per question at temperature 0 with a 768-token limit, identical prompts and no tools. The original side uses the pinned OpenAI first-marker scorer. On the Harbor side the same extractor converts the independent reply to a number before native replay. The calculator-enabled upstream sampler is separate.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | ---: | ---: | --- | --- |
| Paired chat with native answer replay | `gpt-4.1-mini-2025-04-14` | Accuracy (%) | 3 | 132 per round | 90.66 ± 0.67 | 90.91 ± 0.44 |

The panel covers 132 of 1,319 test tasks (10.01%). The metadata uses all 8,792 adapted tasks as its denominator (1.50%). We report the mean and sample SEM across rounds. The earlier single run over all 1,319 test items is historical and excluded from the three rounds.
The [experiment record](parity_experiment.json) contains the run percentages. The [evidence index](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/389) links the [public score records](https://huggingface.co/datasets/steinwang/harbor-parity-gsm8k-mmlu-public/tree/6493b3ae65c266b7aa580ca314ba307570b3ca20/adapters/gsm8k) and their SHA-256 manifest. See [offline verification](REPRODUCE.md) for the scope of the redactions.

The paired runs used `fae3f45`. Compared with `bf29fd8`, the task files differ only in resource settings and pre-grading cleanup. The question, answer, image, solution and grading code are unchanged.

The standard CLI check used mini-swe-agent 3.1.0 with `gpt-4.1-mini-2025-04-14` and Podman on the updated tasks. Round 1 includes the previously reported smoke trial (reward 1). On a fixed 10-task subset of the 132-task panel, it scored **9/10, 9/10 and 9/10** (27/30). These tool-enabled trials are separate from the paired scores and costs.

```bash
uv run --project src/gsm8k --locked gsm8k --split parity --output-dir runs/gsm8k-parity
uv run --project src/gsm8k --locked harbor trial start --path runs/gsm8k-parity/gsm8k-test-0002 \
  --env podman --agent mini-swe-agent --model openai/gpt-4.1-mini-2025-04-14
```

Use `--split parity` on both `gsm8k` and `python -m gsm8k.parity` to select the same 132 IDs. See [both runner commands](PARITY.md) and [offline score verification](REPRODUCE.md). The adapter fork hosts the comparison runner. The archived Harbor agent was `gsm8k-answer-replay@1.0.0`. The live paired-chat agent is available for new runs.

## Notes & Caveats

On 2026-12-21 we matched each unique task digest to [Registry #393 at 14fbd147](https://github.com/harbor-framework/harbor-datasets/pull/393) and checked both native Harbor 0.30.0 rewards.

| Split | Oracle reward 1 | NOP reward 0 |
| --- | ---: | ---: |
| Test | 1,319 / 1,319 | 1,319 / 1,319 |
| Train | 7,473 / 7,473 | 7,473 / 7,473 |

Only test tasks enter parity. The paired comparison uses host-side extraction and native replay. It does not measure live tool use.

The Harbor prompt asks for a single number in `/app/output/answer.txt`. The verifier uses exact matching after stripping surrounding whitespace and valid thousands separators. The original completion extractor accepts answers embedded in additional text.

## Installation / Prerequisites

Install `uv`, Python 3.12, and a functioning Docker or Podman backend. Harbor 0.30 requires an engine kernel with `CONFIG_NFT_FIB_INET` for the offline verifier. The adapter requires Harbor >=0.27.0. The lockfile selects 0.30.0. Run `uv run pytest` from the adapter directory.

## Troubleshooting

For a missing reward, inspect `verifier/test-stdout.txt`, `verifier/test-stderr.txt`, and the Harbor trial result. The shell entry invokes `grade.py`, which writes `/logs/verifier/reward.txt`. The agent environment must allow the agent to create `/app/output/answer.txt`.

## Citation

Karl Cobbe et al., *Training Verifiers to Solve Math Word Problems*, 2021. [Paper](https://arxiv.org/abs/2110.14168)

```bibtex
@misc{cobbe2021training,
  title = {Training Verifiers to Solve Math Word Problems},
  author = {Cobbe, Karl and Kosaraju, Vineet and Bavarian, Mohammad and others},
  year = {2021},
  eprint = {2110.14168},
  archivePrefix = {arXiv}
}
```

## Authors & Contributions

Original benchmark by Karl Cobbe and co-authors. Harbor adaptation by stein-wang0226. [OpenAI license](src/gsm8k/LICENSE.openai)
