# MCP Atlas Adapter for Harbor

## Overview

MCP Atlas evaluates how agents use Model Context Protocol (MCP) tools to find and combine information across services such as search, databases, and code execution. The public release contains **500 tasks across 36 MCP servers**. The Harbor adapter generates all 500 task definitions by default. Use `--task-ids` to select a subset. [Paper](https://arxiv.org/abs/2602.00933) · [Dataset](https://huggingface.co/datasets/ScaleAI/MCP-Atlas)

## What is MCP Atlas?

Each task gives the agent a natural-language question and a list of allowed MCP tools. The agent selects and calls tools in the upstream Docker sandbox, then submits a final answer. The original scorer grades each ground-truth claim as fulfilled (`1`), partially fulfilled (`0.5`), or missing (`0`). It reports mean claim coverage and the fraction of scored tasks that reach 50% and 75% coverage. [Benchmark](https://github.com/scaleapi/mcp-atlas)

## Adapter Features

- Reuses the upstream Docker sandbox and adds a client that applies each task's tool allowlist.
- Collects the final answer from `/logs/artifacts/answer.txt`.
- Runs the original Python scorer in a separate verifier, which holds the reference claims and judge credentials.

## Generated Task Structure

```text
datasets/mcp-atlas/<task-id>/
├── instruction.md
├── task.toml
├── environment/   # Dockerfile, tool client, and allowlist
├── tests/         # scorer and reference claims
└── solution/      # answer.txt and solve.sh when a fixed answer is available
```

## Run Evaluation / Harness

Run from the adapters repository root after generating the tasks. The registry release is pending.

Set `EVAL_LLM_MODEL`, `EVAL_LLM_API_KEY`, and `EVAL_LLM_BASE_URL` in your shell. Use a base URL reachable from the verifier container. The scorer appends `/v1/chat/completions`.

### Run an agent

Configure the judge and tool access, then set `AGENT` and `MODEL` for your agent.

```sh
harbor run -p datasets/mcp-atlas -a "$AGENT" -m "$MODEL"
```

### Run Oracle verification with the job config

```sh
harbor run -c src/mcp-atlas/run_mcp-atlas.yaml
```

The YAML reads `datasets/mcp-atlas-oracle`. Generate that dataset with the saved answers as described below. The config runs four trials in parallel, with one judge request per verifier at a time and a 10-minute verifier timeout.

### Oracle construction and results

The public release provides ground-truth claims and recorded tool trajectories. Harbor needs a fixed final answer to replay, so we constructed answers from those inputs. [Dataset schema](https://huggingface.co/datasets/ScaleAI/MCP-Atlas#dataset-structure)

1. **Draft.** Give local `Qwen3-Coder-30B-A3B-Instruct` the prompt, the claims as a coverage checklist, and selected tool outputs as evidence.
2. **Screen.** Keep answers that cite a supplied output for every claim and earn full coverage from the original scorer with local `Qwen3.6-27B`. Both models used temperature 0.
3. **Replay.** Harbor submits the fixed answer to the verifier, which grades it again with the same scorer and judge. Replay requires a judge endpoint and uses the saved final answer.

**All 362 saved answers earned full credit across completed Harbor batches and retries**, with mean reward **1.000**. This covers 362 of the 500 public tasks. A separate live-tool pilot discovered all 14 allowed tools and exercised file access and code execution.

## Usage: Create Task Directories

Download `score_claims.py` into the adapters repository root. The adapter loads the public `train` split from Hugging Face. [MCP Atlas dataset](https://huggingface.co/datasets/ScaleAI/MCP-Atlas) · [Upstream scorer](https://raw.githubusercontent.com/scaleapi/mcp-atlas/main/services/scoring/score_claims.py)

```sh
uv run --project src/mcp-atlas mcp-atlas \
  --scorer score_claims.py --output-dir datasets/mcp-atlas
```

Pass `--dataset MCP-Atlas.parquet` to use a local file for offline generation.

To generate an Oracle set, supply one `TASK_ID.txt` per selected task. For example, put the selected IDs in `oracle-task-ids.txt` with one ID per line.

```bash
mapfile -t task_ids < oracle-task-ids.txt
uv run --project src/mcp-atlas mcp-atlas \
  --scorer score_claims.py \
  --task-ids "${task_ids[@]}" --oracle-dir oracle-answers --require-oracle \
  --output-dir datasets/mcp-atlas-oracle
```

## Comparison with Original Benchmark (Parity)

Formal agent parity is pending. The proposed plan is to:

1. Agree on the submission set, validate its live tool environments, and select a representative parity sample targeting 5–10% of the approved set. Document the sample and add `--split parity`.
2. Wrap the upstream TypeScript agent for Harbor. Match the agent model, judge, sandbox, tool allowlists, fixtures, and execution limits on both runners. Oracle development used local Qwen. Upstream defaults to Gemini, so the parity judge still needs agreement.
3. Run a matched sanity check, then three matched runs per side. Report the raw scores and mean ± sample SEM for claim coverage and both pass rates. [Harbor Agent Guide](https://www.harbor-index.org/tutorial/agent-guide#step-4-discuss-parity-plans-and-implement-agents)

## Notes & Caveats

Some tool servers need network access, credentials, or seeded fixtures. Generate live tasks with `--agent-host` for each outbound host needed by the agent or sandbox setup. Use `--judge-host` to restrict verifier traffic to the judge.

For credentialed tools, configure the credentials and fixtures in a separate upstream sandbox. Set `MCP_ATLAS_SANDBOX_URL` and `MCP_ATLAS_SANDBOX_TOKEN` in the Harbor runtime environment, and allow the sandbox host when generating the tasks. Configure the sandbox for the chosen task's tools. The adapter client filters discovery and calls by the task allowlist. The full set of live environments still needs validation.

## Installation / Prerequisites

Use Python 3.12, `uv`, and Docker on Linux amd64, with a Harbor build that supports separate verifiers.

## Troubleshooting

If a required tool is missing, check `/tmp/mcp-atlas/sandbox.log` in the agent container. In the upstream sandbox image, one Git smoke test failed during Git server startup.

A trial stays unscored if the judge fails to grade every claim. Check verifier connectivity and the Docker egress proxy if responses disconnect. In the local run, a 65-second proxy response deadline resolved the remaining disconnects while retaining the judge allowlist.

## Citation

Upstream code is MIT-licensed and the dataset is CC BY 4.0.

```bibtex
@misc{bandi2026mcpatlas,
  title = {MCP-Atlas: A Large-Scale Benchmark for Tool-Use Competency with Real MCP Servers},
  author = {Bandi, Chaithanya and others},
  year = {2026},
  eprint = {2602.00933},
  archivePrefix = {arXiv},
  url = {https://arxiv.org/abs/2602.00933}
}
```

## Authors & Contributions

Adapter scaffold by [jys-sun](https://github.com/jys-sun).
