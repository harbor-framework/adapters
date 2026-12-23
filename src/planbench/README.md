# PlanBench → Harbor Adapter

## Overview

This adapter converts [PlanBench](https://github.com/karthikv792/LLMs-Planning) into Harbor tasks for planning evaluation.

- **Adapter input:** [Repaired PlanBench checkout](https://github.com/Yuxi-Cheng/LLMs-Planning/tree/d7e213937fc89850352cfa25f4dbf5ead11f2cd3)
- **Pinned revision:** `d7e213937fc89850352cfa25f4dbf5ead11f2cd3`
- **Adapted size:** 15,568 tasks from 53 domain/task prompt files
- **Metric:** Accuracy for non-verification tasks and three metrics for plan verification

## What is PlanBench?

[PlanBench](https://github.com/karthikv792/LLMs-Planning) evaluates planning and reasoning about state changes. Domains include Blocksworld, Logistics, Depots, and obfuscated variants. This adapter covers the original multi-task benchmark.

## Adapter Features

- All 53 checked-in domain/task prompt files, retaining the source configuration variants and stable instance IDs.
- Original natural-language prompts with matching file-output instructions before and after the query on both sides.
- VAL checks plan validity. The execution scorer compares the final state. Verification uses three upstream metrics.
- Independently recomputed optimal costs using Fast Downward A* with LM-cut.
- Within each domain/task file, rank instance IDs by the SHA-256 of `planbench-parity-42:{domain}:{file_stem}:{instance_id}`, retaining `ceil(N/10)`. This selects 1,563 tasks.

## Generated Task Structure

```text
datasets/planbench/
├── planbench-blocksworld-task-1-plan-generation-1/  (example layout)
│   ├── instruction.md
│   ├── task.toml
│   ├── environment/Dockerfile
│   ├── solution/
│   │   ├── answer.txt
│   │   └── solve.sh
│   └── tests/
│       ├── domain.pddl
│       ├── instance.pddl
│       ├── score.py
│       └── test.sh
└── ...
```

The verifier reads the collected answer and the task-specific planning data.

## Run Evaluation / Harness

Run the oracle on the generated tasks locally.

```bash
harbor run -p /path/to/tasks -a oracle
```

The reference `run_planbench.yaml` defaults to oracle with four concurrent trials.

For Codex, follow the paired setup below. After the registry tag is published, `harbor run -d planbench/planbench@parity -a oracle` selects the same 1,563 tasks.

## Usage: Create Task Directories

Clone the pinned source and generate the tasks from the adapters checkout.

```bash
git clone https://github.com/Yuxi-Cheng/LLMs-Planning.git /path/to/prepared-upstream
git -C /path/to/prepared-upstream checkout d7e213937fc89850352cfa25f4dbf5ead11f2cd3
```

```bash
cd src/planbench
uv sync
uv run planbench --source-dir /path/to/prepared-upstream \
  --output-dir /path/to/tasks
```

The CLI supports these options.

- `--output-dir PATH` — write tasks under this directory
- `--overwrite` — replace existing generated tasks
- `--limit N` — generate a small sample
- `--task-ids ...` — generate selected task IDs
- `--source-dir PATH` — use the pinned source checkout (required)
- `--split parity` — generate the deterministic 1,563-task subset
- `--optimal-costs PATH` — override the bundled cost file

## Comparison with Original Benchmark (Parity)

Both runners used Codex CLI 0.118.0, `gpt-6-luna`, disabled web search and a 1,800-second timeout. Each trial ran in a fresh container. Scores are mean ± sample SEM across paired rounds on the same tasks. The model ID was undated.

**Three rounds on the 1,563-task subset**

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|---|---|---|---:|---:|---:|---:|
| codex@0.118.0 | gpt-6-luna | accuracy (%) | 3 | 1,404 | 61.16% ± 1.32% | 61.23% ± 0.19% |
| codex@0.118.0 | gpt-6-luna | binary (%) | 3 | 159 | 74.00% ± 1.64% | 77.99% ± 1.31% |
| codex@0.118.0 | gpt-6-luna | with_type (%) | 3 | 159 | 66.88% ± 1.17% | 71.49% ± 1.37% |
| codex@0.118.0 | gpt-6-luna | with_explanation (%) | 3 | 159 | 59.12% ± 0.36% | 62.89% ± 1.31% |

Each round covers 1,404 non-verification tasks and 159 verification tasks. `binary` checks whether the plan is valid. For an invalid plan, `with_type` also requires the failure category and `with_explanation` requires a matching explanation. Each runner retried one timed-out task. Regrading changed only Logistics execution scores.

**Non-verification accuracy by task type**

| Task type | Tasks per run | Original | Harbor |
|---|---:|---:|---:|
| Plan generation | 228 | 52.92% ± 2.85% | 52.78% ± 0.15% |
| Plan optimality | 170 | 42.94% ± 1.80% | 45.49% ± 1.74% |
| Plan reuse | 149 | 71.36% ± 1.47% | 70.02% ± 1.36% |
| Plan generalization | 112 | 68.45% ± 0.79% | 65.18% ± 0.89% |
| Replanning | 149 | 72.48% ± 1.40% | 73.83% ± 0.77% |
| Plan execution | 149 | 60.85% ± 2.93% | 63.98% ± 1.57% |
| Goal shuffling | 149 | 60.63% ± 4.69% | 59.96% ± 1.47% |
| Full to partial | 149 | 63.31% ± 2.13% | 59.51% ± 0.98% |
| Partial to full | 149 | 66.22% ± 1.75% | 68.01% ± 0.22% |

**Verification follow-ups**

On the 159 verification tasks, the original runner and Harbor scored 105, 104, 110 vs 118, 112, 111 on `with_type` and 94, 93, 95 vs 104, 97, 99 on `with_explanation`. Neither pair of ranges overlapped. Both scorers reproduced all 954 verification results. The original runner went first in all 477 pairs.

We kept the same 159 tasks and ran two separate checks. First we varied which runner started first under the original CLI settings. For the second check, we [fixed six rounds in advance](https://github.com/Yuxi-Cheng/LLMs-Planning/blob/d7e213937fc89850352cfa25f4dbf5ead11f2cd3/harbor_parity/validation/verification_design.json), sent low effort explicitly and reversed the order of the first requests for each task in each two-round block. The runners answered independently. The initial request bodies in each of the 954 scored pairs matched except for the session cache key.

| Experiment | Metric | Original correct per round | Harbor correct per round | Original mean ± SEM | Harbor mean ± SEM | Ranges overlap |
|---|---|---|---|---:|---:|:---:|
| Balanced starts | binary | 118, 125, 119, 121, 118, 109 | 123, 115, 126, 126, 120, 124 | 74.42% ± 1.36% | 76.94% ± 1.09% | Yes |
| Balanced starts | with_type | 110, 117, 111, 115, 108, 108 | 112, 107, 116, 115, 110, 116 | 70.13% ± 0.96% | 70.86% ± 0.94% | Yes |
| Balanced starts | with_explanation | 103, 108, 100, 107, 101, 97 | 100, 94, 110, 106, 104, 104 | 64.57% ± 1.09% | 64.78% ± 1.41% | Yes |
| Explicit low effort | binary | 96, 92, 87, 95, 92, 93 | 87, 88, 100, 92, 93, 87 | 58.18% ± 0.81% | 57.34% ± 1.29% | Yes |
| Explicit low effort | with_type | 72, 71, 68, 73, 77, 75 | 73, 73, 81, 68, 75, 72 | 45.70% ± 0.81% | 46.33% ± 1.10% | Yes |
| Explicit low effort | with_explanation | 54, 52, 52, 54, 54, 54 | 53, 53, 63, 51, 53, 55 | 33.54% ± 0.27% | 34.38% ± 1.10% | Yes |

Both follow-ups met the range-overlap criterion on all three verification metrics. With explicit low effort each runner led in three rounds on `with_type` and in three on `with_explanation`. On `with_type`, the original runner alone passed 111 pairs and Harbor alone passed 117.

**Reproduce both runners**

Set `ADAPTER` to the absolute path of `src/planbench`, `FORK` to the pinned checkout and `TASKS` to the generated task directory. Set `OPENAI_API_KEY` and, for a custom Responses endpoint, `OPENAI_BASE_URL` in the environment. Both containers must reach the same endpoint. The [parity guide](https://github.com/Yuxi-Cheng/LLMs-Planning/tree/d7e213937fc89850352cfa25f4dbf5ead11f2cd3/harbor_parity) covers the original CLI settings, per-answer scoring and the frozen verification schedule. The example below uses explicit low effort.

```bash
cd "$FORK"
docker build -t planbench-task:local "$ADAPTER/src/planbench/task-template/environment"
docker build -t planbench-codex:0.118.0 - < harbor_parity/validation/Dockerfile.codex
export MATCHED_AGENT_IMAGE=$(docker image inspect --format '{{.Id}}' planbench-codex:0.118.0)
python harbor_parity/prepare.py --split parity --output /tmp/planbench-inputs.json
python harbor_parity/validation/verification_schedule.py /tmp/planbench-inputs.json /tmp/verification
INPUTS=/tmp/verification/r0/inputs.json
python harbor_parity/validation/match_tasks.py "$INPUTS" "$TASKS" \
  /tmp/planbench-matched "$MATCHED_AGENT_IMAGE" --base-config "$ADAPTER/codex-luna.toml" \
  --codex-config /tmp/planbench-codex.toml
python harbor_parity/run_codex.py --inputs "$INPUTS" \
  --output-dir /tmp/planbench-original --image "$MATCHED_AGENT_IMAGE" \
  --codex-version 0.118.0 --model gpt-6-luna --reasoning-effort low \
  --web-search disabled --answer-file answer.txt --timeout 1800
harbor run -p /tmp/planbench-matched -a codex -m openai/gpt-6-luna \
  --ak version=0.118.0 --ak config=/tmp/planbench-codex.toml \
  --ak reasoning_effort=low --ak web_search=disabled
```

These commands run each side independently on the six-pair sanity check. Use fresh output directories for each run. For rounds 1–6, coordinate the first request for each pair using that round’s `order.json`. For all 1,563 tasks, use `/tmp/planbench-inputs.json`.

## Notes & Caveats

- **Source.** The three original rounds used `71dc1e4`. Revision `2fcb0c8` tightened VAL exit handling and kept the prompts unchanged. The [current fork](https://github.com/Yuxi-Cheng/LLMs-Planning/tree/d7e213937fc89850352cfa25f4dbf5ead11f2cd3/harbor_parity) documents the shared parser and reference repairs, including 49 missing verification references and 12 regenerated Logistics records. Both runners add identical instructions around each prompt to save `/app/answer.txt`.
- **Execution.** In 285 Logistics tasks the worked examples omit the type predicates `airplane`, `city`, `location`, `obj` and `truck`. Both scorers now omit them from the reference and the response. The lists of `at`, `in`, `in-city` and `airport` facts must match exactly. Regrading the archived answers changed 0/87 on both sides to 54/87 original and 60/87 Harbor.
- **Plans.** Both scorers check action argument counts and object names before calling VAL. Unexpected VAL failures raise errors. A missing answer scores zero. On 307 replanning tasks the goal already holds, so a saved response such as “No valid plan exists.” can parse as a valid empty plan.
- **Environment.** Harbor runs the verifier in the agent’s container after the agent finishes. The original runner scores the saved file separately. Both agents used image `sha256:22cfc6c9fb5236309000d54328a13244f3066fa0922c2de77d03f85f67eb2fdc` with VAL and Tarski available. We found no explicit calls to either tool in the 954 historical verification sessions.
- **Diagnosis.** Of Harbor's 22 extra `with_type` credits, 15 came from the validity verdict and seven from error classification. In 106 of 120 disagreements both agents supplied the final answer in the first tool request. Of the 40 tasks favoring Harbor, 13 still favored Harbor in the balanced check, 12 favored the original and 15 tied. For `with_explanation`, 16 of the 18 extra credits came from pairs with different validity scores. Blocksworld verification task 489 went from 0/3 vs 3/3 on `with_type` to 6/6 on both sides with balanced starts. The first experiment cannot separate runner and order effects.
- **Effort.** Both runners originally requested `low` on the command line. In offline replay, Codex 0.118.0 omitted the effort setting on both sides. With `reasoning.effort=low` explicitly set, both sides scored lower. On the 84 valid plans, the original and Harbor correctly accepted 216/504 and 207/504 in six rounds, respectively, compared with 191/252 and 203/252 in the first three. We report the configurations separately.
- **Retries.** Five rate-limited attempts affected four tasks in round six. All five retries succeeded, changing the order of three scored pairs. A request on a fifth task timed out and recovered within the trial. [Excluding all five tasks from both sides across all six rounds](https://huggingface.co/datasets/Yuxi-Cheng/planbench-parity-evidence/blob/320e718cf4eccd14e668055f88ee1e9c582365b1/adapters/planbench/results_collection/review-173/without_transport_issues.json) kept all three ranges overlapping.
- **Validation.** The earlier full Harbor oracle passed 15,568/15,568 with zero exceptions. On the regenerated dataset, the oracle and verifier scripts passed all 15,568 tasks. Harbor also passed 646 targeted oracle trials. VAL independently confirmed all 1,584 verification labels and failure categories.

[Evidence and replay instructions](https://huggingface.co/datasets/Yuxi-Cheng/planbench-parity-evidence/blob/320e718cf4eccd14e668055f88ee1e9c582365b1/adapters/planbench/README.md) · [Earlier three-round results](https://huggingface.co/datasets/Yuxi-Cheng/planbench-parity-evidence/tree/355fbe28708d8fb4d3f1111393744c1f8c6a325f/adapters/planbench/parity/final) · [Dataset PR #343](https://github.com/harbor-framework/harbor-datasets/pull/343)

## Installation / Prerequisites

- Python 3.13+
- `uv` and Git
- Harbor CLI ([experiment revision](https://github.com/harbor-framework/harbor/tree/96c86af3bc6d7e92f21fc771d21273be4714c8e9))
- Docker
- PyYAML 6.0.2 for the original runner and `OPENAI_API_KEY` for model runs

## Troubleshooting

- Check the pinned checkout if task generation fails. For an unexpected VAL exit, inspect `/logs/verifier/val.txt`.

## Citation

```bibtex
@article{valmeekam2023planbench,
  title={PlanBench: An Extensible Benchmark for Evaluating Large Language Models on Planning and Reasoning about Change},
  author={Valmeekam, Karthik and Marquez, Matthew and Olmo, Alberto and Sreedharan, Sarath and Kambhampati, Subbarao},
  journal={Advances in Neural Information Processing Systems},
  volume={36},
  pages={38975--38987},
  year={2023}
}
```

## Authors & Contributions

Yuxi Cheng developed the Harbor adapter.

## Acknowledgement

We thank the PlanBench authors for releasing the benchmark and evaluation code.
