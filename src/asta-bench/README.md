# ASTA Bench → Harbor Adapter

## Overview

[AstaBench](https://github.com/allenai/asta-bench) (Allen Institute for AI) is a suite of scientific-agent benchmarks spanning literature search, scientific QA, data-driven discovery, and code execution. This adapter translates all 11 AstaBench families into Harbor tasks: **2,403 tasks** (1,918 test + 485 validation).

- **Domains**: literature understanding (LitQA2, ArxivDIGESTables, SQA, Paper-Finder), end-to-end discovery (DiscoveryBench, E2E-Bench, E2E-Bench-Hard), code/data-science (DS-1000, SUPER), reproducible science (CORE-Bench-Hard).
- **Language**: English.
- **Splits/sizes**: per-family counts are in the table below and in [`adapter_metadata.json`](./adapter_metadata.json).
- **Provenance**: [AstaBench: Rigorous Benchmarking of AI Agents with a Scientific Research Suite](https://arxiv.org/abs/2510.21652) (Bragg et al., ICLR 2026). Each family keeps its upstream license; several datasets are gated on Hugging Face (`allenai/asta-bench`, `allenai/super`).
- **Upstream harness**: AstaBench is built on [Inspect AI](https://inspect.aisi.org.uk/); each family is an Inspect `Task` with its own scorer. Harbor does not run Inspect tasks, so every family is re-expressed as a Harbor task with a verifier-side scorer.
- **Not shipped** (see Notes & Caveats): one SUPER "Auto" sample (`checkdst`, whose entrypoint cannot run). Upstream evaluates 2,404 samples; the adapter ships 2,403.

| Family | Test | Validation | Scoring |
|---|---:|---:|---|
| `litqa2-fulltext` | 75 | 10 | exact match on the chosen option |
| `litqa2-fulltext-search` | 75 | 10 | recall@30 over gold papers |
| `arxivdigestables-clean` | 100 | 70 | LLM judge (recall of gold table statements) |
| `paper-finder` | 267 | 66 | F1 over gold papers; LLM relevance judge for semantic queries |
| `sqa` | 100 | 100 | LLM judge (rubric, precision, citations) |
| `discoverybench` | 239 | 25 | LLM judge (hypothesis match score) |
| `super-expert` | 45 | 49 | test (Expert): exact match on reported metrics; validation (Auto): the submitted entrypoint command must run cleanly |
| `ds1000` | 900 | 100 | hidden unit tests |
| `core-bench-hard` | 37 | 35 | prediction-interval check on `report.json` |
| `e2e-bench` | 40 | 10 | LLM judge (rubric) |
| `e2e-bench-hard` | 40 | 10 | LLM judge (rubric) |
| **Total** | **1,918** | **485** | |

## What is ASTA Bench?

AstaBench evaluates whether agents can do research-grade scientific work end to end: find relevant papers, answer questions from the literature, build comparison tables, derive hypotheses from data, and reproduce computational results. Each family ships its own scorer; metrics range from exact-match accuracy (LitQA2) to F1 over candidate paper sets (Paper-Finder), LLM-judged rubric scores (SQA, E2E-Bench, ArxivDIGESTables, DiscoveryBench) and prediction-interval checks (CORE-Bench-Hard). It powers the [public leaderboard](https://huggingface.co/spaces/allenai/asta-bench-leaderboard).

## Adapter Features

- **Scoring ported from upstream.** Each `tests/run_scorer.py` copies the upstream Inspect scorer's parsing, formulas, judge prompts and judge parameters. Judge calls go through `litellm`.
- **Separate verifier.** Harbor grades in a fresh container that receives only the declared artifacts (`/app/answer.txt`; `/app/report.json` for CORE-Bench; the replay record for SUPER Auto).
- **Outages are not scores.** A missing or invalid answer scores 0. A judge or verifier failure records no reward.
- **Two packagings of the same tasks.** The default *bridge* packaging adds the Inspect runtime so upstream's own solver can run (used for parity). `--cli` is for standard agents.
- **`InspectSolver` bridge agent** (`asta_bench.inspect_solver:InspectSolver`) runs `inspect eval --solver astabench/react --no-score` in the task container and writes the completion to `/app/answer.txt`.
- **Literature tools.** `paper-finder`, `sqa` and both `litqa2` families give standard agents the Asta tools through a stdio MCP proxy (`ASTA_TOOL_KEY`).
- **Oracle.** Deterministic families submit the gold answer through the real scorer. LLM-judged families use a per-task random nonce, which checks the task wiring, not the judge.
- **DS-1000** reuses the sibling [`src/ds1000`](../ds1000) adapter for dataset loading and the Docker image.

## Generated Task Structure

```
asta-bench/
├── {family}-{split}-{sample_id}/
│   ├── task.toml                 # name = "allenai/asta-bench__{family}-{split}-{sample_id}"
│   ├── instruction.md            # upstream task input + where to write the answer
│   ├── environment/
│   │   ├── Dockerfile            # task image; bridge packaging adds the Inspect runtime layer
│   │   └── workspace/            # task files; inspect_config.json (bridge packaging only)
│   ├── solution/
│   │   └── solve.sh              # oracle
│   └── tests/
│       ├── test.sh               # shared verifier contract; writes /logs/verifier/reward.txt
│       ├── run_scorer.py         # port of the upstream scorer (run_test.py for ds1000)
│       └── config.json           # gold data; never in the agent image
```

The adapter is a standalone uv package:

```
src/asta-bench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_asta-bench.yaml              # oracle
├── run_asta-bench_inspect-ai.yaml   # Inspect-AI bridge agent
├── run_asta-bench_cli.yaml          # standard CLI agent (claude-code)
└── src/asta_bench/
    ├── adapter.py
    ├── main.py
    ├── parity_task_ids.txt
    ├── asta_mcp/                    # stdio MCP proxy for the Asta literature tools
    ├── benchmarks/                  # one builder per family + base.py
    ├── inspect_solver/              # InspectSolver bridge agent
    └── task-template/
```

## Run Evaluation / Harness

All commands run from the repository root. `uv run --project src/asta-bench --with harbor==0.26.0` runs the Harbor CLI inside this adapter's environment so the bridge agent resolves by import path. On Daytona use `--with 'harbor[daytona]==0.26.0' --with 'daytona==0.232.0'` and add `-e daytona`.

### Running with Datasets Registry

```bash
# Oracle agent
uv run --project src/asta-bench --with harbor==0.26.0 --with 'supabase<3' harbor run -d allenai/asta-bench

# Specific agent + model (CLI packaging)
uv run --project src/asta-bench --with harbor==0.26.0 --with 'supabase<3' harbor run -d allenai/asta-bench-cli -a <agent_name> -m "<model_name>"

# Parity subset (bridge agent)
uv run --project src/asta-bench --with harbor==0.26.0 --with 'supabase<3' harbor run -d allenai/asta-bench@parity \
  --agent-import-path asta_bench.inspect_solver:InspectSolver -m anthropic/claude-haiku-4-5
```

### Using Job Configurations

```bash
# Oracle
uv run --project src/asta-bench --with harbor==0.26.0 --with 'supabase<3' harbor run -c src/asta-bench/run_asta-bench.yaml

# Inspect-AI bridge agent (the parity path)
uv run --project src/asta-bench --with harbor==0.26.0 --with 'supabase<3' harbor run -c src/asta-bench/run_asta-bench_inspect-ai.yaml

# Standard CLI agent (claude-code) on the CLI packaging
uv run --project src/asta-bench --with harbor==0.26.0 --with 'supabase<3' harbor run -c src/asta-bench/run_asta-bench_cli.yaml

# Resume a job
uv run --project src/asta-bench --with harbor==0.26.0 --with 'supabase<3' harbor jobs resume -p /path/to/jobs/directory
```

### Running Individual Trials

```bash
# Oracle
uv run --project src/asta-bench --with harbor==0.26.0 --with 'supabase<3' harbor run -p datasets/asta-bench/asta-bench-inspect-ai/<task_id>

# Standard agent on the CLI packaging
uv run --project src/asta-bench --with harbor==0.26.0 --with 'supabase<3' harbor run -p datasets/asta-bench/asta-bench-cli/<task_id> -a <agent> -m "<model>"

# Bridge agent
uv run --project src/asta-bench --with harbor==0.26.0 --with 'supabase<3' harbor run -p datasets/asta-bench/asta-bench-inspect-ai/<task_id> \
  --agent-import-path asta_bench.inspect_solver:InspectSolver \
  -m anthropic/claude-haiku-4-5
```

## Usage: Create Task Directories

```bash
cd src/asta-bench
uv sync

# Inspect-AI bridge packaging (default output: datasets/asta-bench/asta-bench-inspect-ai)
uv run asta-bench --output-dir ../../datasets/asta-bench/asta-bench-inspect-ai

# Standard CLI-agent packaging
uv run asta-bench --output-dir ../../datasets/asta-bench/asta-bench-cli --cli

# Parity subset only
uv run asta-bench --split parity --output-dir ../../datasets/asta-bench/asta-bench-parity
```

Flags:
- `--output-dir` — where to write tasks (default `datasets/asta-bench/asta-bench-inspect-ai`).
- `--cli` — generate the standard CLI-agent packaging. If the output directory does not end in `cli`, tasks go to a sibling `<name>-cli`.
- `--split` — `test`, `validation`, `all` (default: both), or `parity`.
- `--families` — subset of families (default: all 11).
- `--limit` — first N tasks per (family, split).
- `--task-ids` — only these task ids.
- `--overwrite` — overwrite existing task directories.

Generation needs `HF_TOKEN` with access to the gated `allenai/asta-bench` and `allenai/super` datasets. Task ids are `<family>-<split>-<sanitized_sample_id>`.

## Comparison with Original Benchmark (Parity)

Scenario 3 (custom agent): both sides run AstaBench's `astabench/react` Inspect solver with the same model, tools, prompts and limits.

- **Original**: [`smiky2011/asta-bench`](https://github.com/smiky2011/asta-bench/tree/claude-haiku-judges), a fork whose README lists its changes, scored by its own Inspect scorers.
- **Harbor**: the `InspectSolver` bridge, scored by the Harbor verifier.
- **Subset**: 150 tasks (114 test + 36 validation) from all 11 families, in proportion to family size (minimum 5).
- **Metric**: mean of each task's upstream headline metric, in percent.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| inspect-solver@0.1.0 (`astabench/react`) | claude-haiku-4-5 | Mean reward (%) | 3 | 150 (6.2%) | 25.09 ± 1.66 | 25.56 ± 1.12 |
| Same runs, `submit()` answer scored for LitQA2-FullText and E2E-Bench | claude-haiku-4-5 | Mean reward (%) | 3 | 150 (6.2%) | 27.68 ± 2.11 | 27.34 ± 1.27 |

Per-run scores: original 28.16, 22.44, 24.67; Harbor 24.25, 27.80, 24.64. Second row: original 31.00, 23.77, 28.27; Harbor 26.54, 29.82, 25.66. The run ranges overlap in both rows.

Per family (mean ± SEM over the 3 runs, %):

| Family | Tasks | Original | Harbor |
|---|---:|---:|---:|
| `arxivdigestables-clean` | 14 | 36.1 ± 1.4 | 33.5 ± 2.3 |
| `core-bench-hard` | 7 | 71.4 ± 8.2 | 57.1 ± 8.2 |
| `discoverybench` | 22 | 20.4 ± 3.9 | 20.0 ± 1.7 |
| `ds1000` | 30 | 24.4 ± 4.8 | 26.7 ± 3.8 |
| `e2e-bench` | 5 | 2.2 ± 2.2 | 0.0 ± 0.0 |
| `e2e-bench-hard` | 5 | 0.0 ± 0.0 | 0.6 ± 0.6 |
| `litqa2-fulltext` | 7 | 0.0 ± 0.0 | 9.5 ± 4.8 |
| `litqa2-fulltext-search` | 7 | 9.5 ± 4.8 | 14.3 ± 0.0 |
| `paper-finder` | 28 | 10.5 ± 0.8 | 9.5 ± 1.4 |
| `sqa` | 17 | 67.7 ± 2.3 | 71.9 ± 1.4 |
| `super-expert` | 8 | 8.3 ± 2.1 | 8.3 ± 5.5 |

In the second row, `litqa2-fulltext` is 52.4 ± 12.6 vs 42.9 ± 8.2; `e2e-bench` is 5.1 ± 2.5 vs 6.0 ± 2.3; `e2e-bench-hard` is 1.2 ± 1.2 vs 1.2 ± 1.2 (original vs Harbor).

**Standard CLI agent.** One Harbor-only run of `claude-code@2.1.325` (model `claude-haiku-4-5`) on the CLI packaging of the parity subset shows that the tasks are usable by a standard agent.

| Agent | Model | Metric | Runs | Dataset Size | Harbor |
|-------|-------|--------|------|--------------|--------|
| claude-code@2.1.325 | claude-haiku-4-5 | Mean reward (%) | 1 | 150 (6.2%) | 42.05 |

All 150 tasks were scored. Per family (%): `arxivdigestables-clean` 29.4, `core-bench-hard` 57.1, `discoverybench` 30.7, `ds1000` 83.3, `e2e-bench` 20.8, `e2e-bench-hard` 31.6, `litqa2-fulltext` 42.9, `litqa2-fulltext-search` 0.0, `paper-finder` 11.5, `sqa` 75.7, `super-expert` 18.8.

**Oracle.** All 2,403 tasks scored 1.0 before the move to a separate verifier. With the current verifier, one task per family and split (22 tasks) was rechecked: 1.0 with the reference solution and 0.0 with a wrong one. All 49 SUPER Auto tasks were also rechecked at 1.0.

**Reproduction.**

```bash
# Harbor side (repository root). Generate the parity subset, then run the bridge agent.
cd src/asta-bench && uv run asta-bench --split parity \
  --output-dir ../../datasets/asta-bench/asta-bench-parity && cd ../..
export ANTHROPIC_API_KEY=... ANTHROPIC_BASE_URL=... HF_TOKEN=... ASTA_TOOL_KEY=...
uv run --project src/asta-bench --with 'harbor[daytona]==0.26.0' --with 'daytona==0.232.0' --with 'supabase<3' harbor run -y \
  -c src/asta-bench/run_asta-bench_inspect-ai.yaml \
  -p datasets/asta-bench/asta-bench-parity \
  -e daytona --override-memory-mb 8192 --override-storage-mb 10240 -n 20

# Original side, in a checkout of the fork (Python 3.11), installed from its lock file.
git clone -b claude-haiku-judges https://github.com/smiky2011/asta-bench && cd asta-bench
uv sync --frozen
uv run --frozen python scripts/harbor_parity_original_side.py \
  --tasks-dir <adapters repo>/datasets/asta-bench/asta-bench-parity \
  --log-dir logs/harbor-parity/run-1 \
  --model anthropic/claude-haiku-4-5 --concurrency 4
```

Links: [original benchmark](https://github.com/allenai/asta-bench) · [fork used for parity](https://github.com/smiky2011/asta-bench/tree/claude-haiku-judges) · [adapter PR](https://github.com/harbor-framework/adapters/pull/43) (migrated from [harbor#1654](https://github.com/harbor-framework/harbor/pull/1654)) · [dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/230) · [parity and oracle artifacts](https://huggingface.co/datasets/hqefheq/asta-bench-parity/tree/5fbb2aa2ff96422fd0447c573f3038b177018bbd/adapters/asta-bench).

## Notes & Caveats

**Differences from upstream**

- **Tasks**: one SUPER Auto sample (`checkdst`) is not shipped because its entrypoint cannot run.
- **Judges**: all judges default to `claude-haiku-4-5`. Upstream uses `gpt-4o` (Paper-Finder, ArxivDIGESTables, DiscoveryBench), `gemini-3-flash-preview` (SQA) and `claude-sonnet-4-6` (E2E-Bench). Set `JUDGE_MODEL` to use another Anthropic or OpenAI model.
- **SUPER Auto**: upstream reads an execution history that the agent can write. Here the agent submits its command, which is replayed for 15 seconds as an unprivileged user in the agent's final environment, and upstream's rule is applied to the result. As upstream, the rule only checks that the entrypoint's file name appears in the command.
- **DS-1000**: images use DS-1000's own pins (`pandas` 1.5.3, `scipy` 1.12.0, `matplotlib` 3.8.4). Upstream's shared sandbox has 2.2.2, 1.15.3 and 3.10.0, which can change individual results.
- **DS-1000 grading**: tests must also print a completion marker, so exiting early does not pass. The submission shares a process with the tests, so this is not a full sandbox.
- **ArxivDIGESTables**: the CLI packaging does not include upstream's `snippet_search` tool.
- **Asta tools**: the CLI packaging does not apply upstream's paper date cutoff; the bridge does.
- **Time limits**: upstream has none. Harbor's per-task agent timeout was applied to both parity sides.

**Parity**

- **Answer formatting**: `astabench/react` puts prose before the submitted answer, so most LitQA2 and E2E-Bench completions do not parse and score 0 on both sides. The second parity row scores the submitted answer instead.
- **E2E-Bench judging**: as upstream, one judge reply without the expected JSON sets the whole task to 0. This affects most E2E-Bench scores in the second row, on both sides.
- **Context overflow**: about a quarter of Paper-Finder trials end with "prompt is too long" and score 0 on both sides.
- **Hardware**: Harbor ran on Daytona with 8 GB memory and 10 GB storage per sandbox, for oracle and parity. `core-bench-hard` declares 16 GB / 30 GB and `e2e-bench*` 20 GB storage, so Daytona needs the override flags shown above. The original side ran on a 16 GB WSL2 machine, 4 samples at a time.

**Limitations**

- The bridge packaging names the upstream task and sample in `/app/inspect_config.json`. Use the CLI packaging to evaluate other agents.
- All tasks have internet access, which agents need for their model API, so public answers can be looked up.
- `ds1000-test-701` fails if the answer ends with a newline, as upstream.

## Installation / Prerequisites

```bash
cd src/asta-bench
uv sync
```

- Docker installed and running (or a Daytona account; use `harbor[daytona]`).
- Python 3.12+ for the adapter. A checkout of the fork for the original side needs **Python 3.11** and `uv sync --frozen`.
- Run Harbor as `uv run --project src/asta-bench --with harbor==0.26.0 --with 'supabase<3' harbor ...` so that `asta_bench.inspect_solver:InspectSolver` is importable. The `oracle` and standard agents need nothing extra.
- Environment variables:
  - `ANTHROPIC_API_KEY` (and optionally `ANTHROPIC_BASE_URL`) — solver and judges.
  - `ASTA_TOOL_KEY` — Asta literature tools; required for `paper-finder`, `sqa`, `litqa2-fulltext` and `litqa2-fulltext-search`.
  - `HF_TOKEN` — dataset generation, and bridge runs (Inspect loads the upstream datasets). It needs access to the gated `allenai/asta-bench` and `allenai/super` datasets. It is not forwarded to standard CLI agents.
  - `OPENAI_API_KEY` / `OPENAI_BASE_URL` — only if you use an OpenAI solver model.

## Troubleshooting

- **`ModuleNotFoundError: No module named 'asta_bench'`** — run Harbor with `uv run --project src/asta-bench --with harbor==0.26.0 --with 'supabase<3' harbor ...` from the repository root and reference the agent with `--agent-import-path asta_bench.inspect_solver:InspectSolver` (not `-a inspect-solver`).
- **Bridge run exits with "first model call was offered only ['submit']"** — the solver did not receive the task's tools. Use `astabench/react`, not bare `react`.
- **A trial shows a verifier error instead of a reward** — the judge call failed after its retries, or the scorer raised. This is deliberate: an outage is not a score. Re-run the trial.
- **Daytona: the job dies before any trial starts** — install `harbor[daytona]`, not plain `harbor`. With Harbor 0.26.0 also add `--with 'daytona==0.232.0'`: the Daytona SDK 2.x releases no longer provide the names Harbor 0.26.0 imports, and Harbor then reports the SDK as missing.
- **Daytona: every trial of one task fails in about 2 seconds with a build error** — a cancelled image build is cached by Daytona; do not interrupt a job while images build. `EnvironmentStartTimeoutError` on a task whose siblings start fine usually means Daytona's build for that image stalled; resume the job later with `harbor jobs resume -f EnvironmentStartTimeoutError`.
- **`TypeError: Cannot instantiate typing.Union`** (original side or bridge) — `anthropic` 2.x is installed; install the fork with `uv sync --frozen`.

## Citation

```bibtex
@inproceedings{astabench,
  title     = {Asta{B}ench: Rigorous Benchmarking of {AI} Agents with a Scientific Research Suite},
  author    = {Jonathan Bragg and Mike D'Arcy and Nishant Balepur and Dan Bareket and
               Bhavana Dalvi Mishra and Sergey Feldman and Dany Haddad and Jena D. Hwang and
               Peter Jansen and Varsha Kishore and Bodhisattwa Prasad Majumder and
               Aakanksha Naik and Sigal Rahamimov and Kyle Richardson and Amanpreet Singh and
               Harshit Surana and Aryeh Tiktinsky and Rosni Vasu and Guy Wiener and
               Chloe Anastasiades and Stefanus Candra and Jason Dunkelberger and
               Daniel Emery and Rob Evans and Malachi Hamada and Regan Huff and
               Rodney Kinney and Matt Latzke and Jaron Lochner and Ruben Lozano-Aguilera and
               Ngoc-Uyen Nguyen and Smita Rao and Amber Tanaka and Brooke Vlahos and
               Peter Clark and Doug Downey and Yoav Goldberg and Ashish Sabharwal and
               Daniel S. Weld},
  booktitle = {The Fourteenth International Conference on Learning Representations},
  year      = {2026},
  url       = {https://openreview.net/forum?id=M7TNf5J26u},
}
```

## Authors & Contributions

This adapter is developed and maintained by [Quan Shi](mailto:qshi@iskrakow.org) from the harbor team

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository.
- Follow the project's coding style and commit guidelines.

## Acknowledgement

API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).
