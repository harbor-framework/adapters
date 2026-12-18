# PlanBench → Harbor Adapter

## Overview

This adapter targets all 15,568 checked-in prompt records in the original PlanBench `plan-bench/` directory. It covers planning, optimality, verification, reuse, generalization, replanning, execution, and three goal-reformulation tasks. It is separate from Blocksworld Hard.

Status: full Harbor oracle validation passed all 15,568 tasks with zero exceptions. Formal parity is in progress; this adapter is not yet published in the registry.

## What is PlanBench?

[PlanBench](https://github.com/karthikv792/LLMs-Planning) evaluates planning and reasoning about state changes. Domains include Blocksworld, Logistics, Depots, and obfuscated variants. This adapter uses the original multi-task benchmark, not the separate static planning leaderboard datasets.

## Adapter Features

- All 53 checked-in domain/task prompt files, retaining the source configuration variants and stable instance IDs.
- Original natural-language prompts with matching file-output instructions before and after the query on both sides.
- VAL plan validation; exact state comparison for execution; three original verification metrics.
- Independently recomputed optimal costs using Fast Downward A* with LM-cut.
- A deterministic stratified parity subset: rank IDs within each domain/task file by SHA-256 of `planbench-parity-42:{domain}:{file_stem}:{instance_id}`, retaining `ceil(N/10)`. This selects 1,563 tasks.

## Generated Task Structure

Each task includes `task.toml`, `instruction.md`, `environment/Dockerfile`, `solution/solve.sh`, and `tests/test.sh`. Reference answers, PDDL, configuration and scorer data are in the solution/verifier directories, not the agent image. The agent saves its answer to `/app/answer.txt`.

## Run Evaluation / Harness

Registry execution will be documented after publication. Before publication, use local generated tasks:

```bash
harbor run -p /path/to/tasks -a oracle
```

The reference `run_planbench.yaml` defaults to oracle with four concurrent trials.

## Usage: Create Task Directories

Clone the repaired source and pin the revision before generation:

```bash
git clone https://github.com/Yuxi-Cheng/LLMs-Planning.git /path/to/prepared-upstream
git -C /path/to/prepared-upstream checkout 2fcb0c836cd66e5d006afed0bab9266e334c8851
```

From `src/planbench/`:

```bash
uv sync
uv run planbench --source-dir /path/to/prepared-upstream \
  --output-dir /path/to/tasks
```

Use `--split parity` for the 1,563-task subset. `--limit`, `--task-ids` and `--overwrite` support task-level development. Use the repaired upstream checkout; verified optimal costs are bundled and checked against the input PDDL hashes. For changed PDDL, regenerate costs and pass `--optimal-costs`. The [upstream fork](https://github.com/Yuxi-Cheng/LLMs-Planning/tree/planbench-harbor-parity) documents original-side preparation and scoring.

## Comparison with Original Benchmark (Parity)

Formal parity is still in progress; final results are not yet available. An initial 11-category paired sanity run completed: original 9/11 and Harbor 8/11 tasks passed all applicable metrics. The original side saved 10/11 answer files; two Harbor trials returned only a chat answer without a tool call. These diagnostic results are not formal parity. A separate paired follow-up appended the same final file-output reminder on both sides: all 22 runs saved answers, original passed 7/11 and Harbor 8/11, and all 11 captured Harbor answers received identical original-side regrades. The adapter now includes this reminder and captures the answer artifact. Five additional paired domain checks completed: original 0/5 and Harbor 3/5, all ten answers saved, with all five Harbor scores reproduced by the original evaluator. These small samples establish execution and scoring checks, not statistical parity; the observed score difference remains part of the diagnostic evidence. The requested experiment is Codex CLI 0.118.0 with `gpt-6-luna`, low reasoning effort, web search disabled, and 1,800-second task timeouts. Both sides will use the same repaired upstream source and file-output instruction.

All three paired rounds use the same frozen selection of 1,563 tasks. Round one is complete. Rounds two and three initially covered 953 tasks in five domains and are being completed with the 500 Blocksworld and 110 Blocksworld_3 tasks from round one. Final per-round scores and mean ± sample SEM will use identical task IDs on both sides across all three rounds.

Sanity runs use Harbor 0.27.0 and Codex CLI 0.118.0; runtime image hashes and upstream revision are recorded locally with each experiment. Model/provider configuration and final runtime pins will accompany the completed results. No maintainer approval of this configuration is claimed here.

Original-side input preparation and a single original-side run can be reproduced using the pinned fork above. Supply API credentials through the environment. Set `MATCHED_AGENT_IMAGE` to the recorded image digest used on both sides; the published experiment evidence will include its build recipe and digest.

```bash
cd /path/to/prepared-upstream
python harbor_parity/prepare.py --split parity --output /tmp/planbench-inputs.json
python harbor_parity/run_codex.py --inputs /tmp/planbench-inputs.json \
  --output-dir /tmp/planbench-original-run-1 --image "$MATCHED_AGENT_IMAGE" \
  --codex-version 0.118.0 --model gpt-6-luna --reasoning-effort low \
  --web-search disabled --answer-file answer.txt --timeout 1800
```

Generate the Harbor subset with `uv run planbench --source-dir /path/to/prepared-upstream --split parity --output-dir /path/to/parity-tasks`. Use the same pinned image, Codex version, model, provider and timeout in the Harbor run configuration. Original answers are scored separately with the fork's `harbor_parity/score.py`; the fork documents its per-task arguments and optimal-cost inputs. The complete three-round configuration and result collection will accompany formal results.

The formal runs use frozen inputs from revision `71dc1e42687802c1dd1d76f02a6d12e76b47c6ac`. The reproduction revision above distinguishes invalid plans from VAL execution failures. Regrading the first round's 1,255 original-side planning trials with this change reproduced every recorded metric. The other 308 trials use execution or verification metrics.

## Notes & Caveats

The checked-in source needs documented repairs before full-task adaptation:

- 49 valid-plan verification references are null; each associated plan was independently checked with VAL before restoring the valid-plan message.
- Mystery state parsing drops a binary relation's second object and appends an underscore to zero-argument predicates.
- Logistics state parsing does not invert readable object names or represent all reference facts. The repair retains exact full-state comparison and renders the previously blank type predicates explicitly.
- Obfuscated plan parsing indexes a dictionary view and looks up a literal `action` key.
- Twelve Logistics generalization prompt/reference records disagree with their checked-in PDDL. They are regenerated from that PDDL using upstream templates and example IDs, correcting numeric-object formatting that truncates multi-digit identifiers.

All repairs must be shared by the original and Harbor sides. Local patch manifests and before/after hashes exist; the repaired source is published on the [Yuxi-Cheng parity branch](https://github.com/Yuxi-Cheng/LLMs-Planning/tree/planbench-harbor-parity). The original prompt set contains duplicate prompts across configuration variants; variants are retained rather than silently deduplicated. Valid zero-action plans are retained; a missing answer file always receives zero. As in the upstream parser, existing text that extracts no actions can pass a task whose goals already hold; this is recorded rather than overridden.

Current checks establish plan validity for 12,499 planning references, matching optimal costs for all 1,692 optimality tasks, state-reference round trips for 1,485 tasks, and verification-reference scoring for 1,584 tasks. All 15,568 generated oracle/verifier script pairs passed in an isolated audit container, with unique task coverage and no failures. The 53 domain/task representatives also passed Harbor oracle with zero exceptions. The full Harbor oracle run subsequently passed all 15,568 unique tasks with zero exceptions. All applicable rewards were 1: accuracy for 13,984 tasks, and binary, with_type, and with_explanation for 1,584 verification tasks. The aggregate CLI display divides each metric by all tasks; per-metric coverage is reported here to avoid interpreting missing metrics as failures.

## Installation / Prerequisites

Python 3.13+, uv, Docker, and the external Harbor CLI are required. Each adapter is an independent uv project. The task image builds VAL and installs Tarski 0.8.2 and NumPy 1.26.4. Preparing optimal costs also requires Fast Downward, pinned to `1eef26b2cbf599a1894606aa898d9d49e1034cb9`.

## Troubleshooting

A null-reference error means the input checkout has not received the documented reference repairs. An absent optimal-cost entry means the verified cost summary does not cover the selected task. Do not replace either with a guessed answer or zero cost. Inspect `/logs/verifier/val.txt` for plan validation failures.

## Citation

Karthik Valmeekam, Matthew Marquez, Alberto Olmo, Sarath Sreedharan, and Subbarao Kambhampati. *PlanBench: An Extensible Benchmark for Evaluating Large Language Models on Planning and Reasoning about Change.* NeurIPS 2023, volume 36, pages 38975–38987.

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

Original benchmark: the PlanBench authors listed above. Harbor adaptation: Yuxi Cheng. Upstream bug fixes and regenerated records will be attributed and linked in the final submission.
