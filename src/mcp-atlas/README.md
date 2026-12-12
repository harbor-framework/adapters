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

We ran the upstream TypeScript agent with DeepSeek V4.1 Flash (`deepseek-flash`) three times per side. We selected 24 of the 362 Oracle-verified tasks (6.6%) to cover both credential-free use (16 tasks) and read-only GitHub use (eight tasks). The upstream claim scorer graded both sets of answers with DeepSeek V4.1 Flash as the judge.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- |
| Upstream Atlas agent | DeepSeek V4.1 Flash | Claim coverage | 3 per side | 24 | 51.56% ± 2.11 pp | 54.78% ± 0.38 pp |
| Upstream Atlas agent | DeepSeek V4.1 Flash | Pass rate at 50% coverage | 3 per side | 24 | 59.72% ± 1.39 pp | 63.89% ± 3.67 pp |
| Upstream Atlas agent | DeepSeek V4.1 Flash | Pass rate at 75% coverage | 3 per side | 24 | 30.56% ± 3.67 pp | 31.94% ± 1.39 pp |

The run-score ranges overlap on all three metrics. Per-task MSEs were `0.0183` for claim coverage, `0.0509` for pass rate at 50%, and `0.0231` for pass rate at 75%, on a 0–1 scale.

A separate Harbor Codex CLI `0.172.0` check with DeepSeek V4.1 Flash completed six tasks with zero exceptions. Five met both pass thresholds. Both GitHub-backed tasks made successful GitHub MCP calls and earned full claim coverage.
[Raw run scores](parity_experiment.json) · [Original benchmark](https://github.com/scaleapi/mcp-atlas) · [Adapter PR](https://github.com/harbor-framework/adapters/pull/172)

Set `MODEL_HOST` and `SANDBOX_HOST` to the provider and sandbox hostnames. For self-starting sandboxes, pass additional `--agent-host` flags for the required package and tool endpoints.

```sh
uv run --project src/mcp-atlas mcp-atlas --scorer score_claims.py \
  --split parity --output-dir datasets/mcp-atlas-parity \
  --agent-host "$MODEL_HOST" --agent-host "$SANDBOX_HOST"
```

Use the same upstream TypeScript harness and tool fixtures on both sides. Build `services/agent-harness` with `npm ci && npm run build` and archive `dist/` and `node_modules/` as `ATLAS_HARNESS_ARCHIVE`. Set `ATLAS_UPSTREAM_REVISION`, `ATLAS_AGENT_BASE_URL`, and `ATLAS_AGENT_API_KEY`. For external sandboxes, use fresh state per task and set the URL and token as described below.

```sh
PYTHONPATH="src/mcp-atlas/src${PYTHONPATH:+:$PYTHONPATH}" \
  harbor run -p datasets/mcp-atlas-parity -a mcp_atlas.parity_agent:AtlasAgent \
  -m deepseek-flash --n-concurrent 1 --disable-verification \
  --jobs-dir jobs/mcp-atlas-parity
```

For the original runner, export the same tasks to `parity-tasks.csv` with `TASK`, `PROMPT`, and `ENABLED_TOOLS` from the generated `environment/atlas-parity-task.json` files. With the upstream harness running, use the following command.

```sh
python run_eval.py --input parity-tasks.csv --output upstream.csv --model deepseek-flash \
  --image ghcr.io/scaleapi/mcp-atlas:1.2.8 --concurrency 1 \
  --max-turns 256 --max-tool-calls 100 --extra-llm-params '{"temperature":0,"max_tokens":4096}'
```

Export Harbor's `agent/answer.txt` files as `harbor.csv` with `task_id` and `response` columns. Use the same `groundtruth.csv` (`TASK`, `PROMPT`, `GTFA_CLAIMS`) and judge endpoint to grade both outputs with the upstream scorer.

```sh
for side in upstream harbor; do
  python services/scoring/score_claims.py --groundtruth-file groundtruth.csv \
    --model-file "$side.csv" --evaluator-model deepseek-flash --output-dir "scores/$side"
done
```

Repeat the paired runs with fresh output paths. [Upstream runner and scoring](https://github.com/scaleapi/mcp-atlas)

## Notes & Caveats

Some tool servers need network access, credentials, or seeded fixtures. Generate live tasks with `--agent-host` for each outbound host needed by the agent or sandbox setup. Use `--judge-host` to restrict verifier traffic to the judge.

For credentialed tools, run the upstream Atlas Docker sandbox with the required credentials and fixtures. Set `MCP_ATLAS_SANDBOX_URL` and `MCP_ATLAS_SANDBOX_TOKEN` in Harbor, and allow the sandbox host when generating tasks. For GitHub, set `GITHUB_TOKEN` in the sandbox. The adapter filters discovery and calls by the task allowlist. Live tool coverage beyond the tested tasks remains open. [Upstream sandbox setup](https://github.com/scaleapi/mcp-atlas/blob/main/services/agent-environment/README.md)

## Installation / Prerequisites

Use Python 3.12, `uv`, and Docker on Linux amd64, with a Harbor build that supports separate verifiers.

## Troubleshooting

If a required tool is missing, check `/tmp/mcp-atlas/sandbox.log` in the agent container. In the upstream sandbox image, one Git smoke test failed during Git server startup.

For the GitHub smoke tests, we built the GitHub MCP server from the same upstream revision the image selects because the release image's npm launcher failed. The affected Python MCP tools (Fetch, CLI, and PubMed) used `mcp<2` in the local sandbox.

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
