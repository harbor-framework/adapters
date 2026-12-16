# MCP Atlas Adapter for Harbor

## Overview

MCP Atlas evaluates how agents use Model Context Protocol (MCP) tools to find and combine information across services such as search, databases, and code execution. The public release contains **500 tasks across 36 MCP servers**. The Harbor adapter generates the **362 tasks with a verified Oracle answer** by default. Pass `--all-tasks` for all 500, or `--task-ids` to select a subset. [Paper](https://arxiv.org/abs/2602.00933) · [Dataset](https://huggingface.co/datasets/ScaleAI/MCP-Atlas)

## What is MCP Atlas?

Each task gives the agent a natural-language question and a list of allowed MCP tools. The agent selects and calls tools in the upstream Docker sandbox, then submits a final answer. The original scorer grades each ground-truth claim as fulfilled (`1`), partially fulfilled (`0.5`), or missing (`0`). It reports mean claim coverage and the fraction of scored tasks that reach 50% and 75% coverage. [Benchmark](https://github.com/scaleapi/mcp-atlas)

## Adapter Features

- Reuses the upstream Docker sandbox, with a small fix so its released tool servers start again (see Notes & Caveats), and adds a client that applies each task's tool allowlist.
- Collects the final answer from `/logs/artifacts/answer.txt`.
- Runs the original Python scorer in a separate verifier, which holds the reference claims and judge credentials.

## Generated Task Structure

```text
datasets/mcp-atlas/<task-id>/
├── instruction.md
├── task.toml
├── environment/   # Dockerfile, tool client, and allowlist
├── tests/         # scorer and reference claims
└── solution/      # answer.txt and solve.sh (every task in the default 362-task set)
```

## Run Evaluation / Harness

Set `EVAL_LLM_MODEL`, `EVAL_LLM_API_KEY`, and `EVAL_LLM_BASE_URL` in your shell. Use a base URL reachable from the verifier container. The scorer appends `/v1/chat/completions`. The Oracle and parity runs used `deepseek-flash`.

### Run from the registry

After the [dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/357) is merged, set `AGENT` and `MODEL` for your agent:

```sh
harbor run -d scaleai/mcp-atlas -a "$AGENT" -m "$MODEL"
```

### Run locally generated tasks

Run from the adapters repository root after generating the tasks as described below.

```sh
harbor run -p datasets/mcp-atlas -a "$AGENT" -m "$MODEL"
```

### Run Oracle verification with the job config

```sh
harbor run -c src/mcp-atlas/run_mcp-atlas.yaml
```

The YAML reads `datasets/mcp-atlas`, generated as described below. The config runs four trials in parallel, with one judge request per verifier at a time and a 20-minute verifier timeout. It retries a trial when the judge fails to grade every claim.

### Oracle construction and results

The public release provides ground-truth claims and recorded tool trajectories. Harbor needs a fixed final answer to replay, so we constructed answers from those inputs. [Dataset schema](https://huggingface.co/datasets/ScaleAI/MCP-Atlas#dataset-structure)

1. **Draft.** Give local `Qwen3-Coder-30B-A3B-Instruct` the prompt, the claims as a coverage checklist, and selected tool outputs as evidence.
2. **Screen.** Keep answers that cite a supplied output for every claim and earn full coverage from the original scorer with local `Qwen3.6-27B`. Both models used temperature 0.
3. **Replay.** Harbor submits the fixed answer to the verifier, which grades it again with the original scorer, here with `deepseek-flash` as judge.

**All 362 answers earned full credit in one Harbor 0.26.0 run** (commit `3cb6273`, with the answers bundled here): mean reward **1.000**, 362 of 362 trials, 0 errors, 57 minutes, on 2026-12-16. The judge served `deepseek-flash` with fingerprint `73542ed2c8053d571c85d712aa4ac397` for all 1,389 calls. `deepseek-flash` grades more strictly than the screening judge: 8 answers implied a claim without stating it and earned `0.5` on that claim, so each was revised to state it explicitly. No other answer text changed. A separate live-tool pilot discovered all 14 allowed tools and exercised file access and code execution.

## Usage: Create Task Directories

Download `score_claims.py` into the adapters repository root. The adapter loads the public `train` split from Hugging Face. [MCP Atlas dataset](https://huggingface.co/datasets/ScaleAI/MCP-Atlas) · [Upstream scorer](https://raw.githubusercontent.com/scaleapi/mcp-atlas/a0b3c97962e5b5e5b5dd7c519cdd699e9804ac16/services/scoring/score_claims.py)

```sh
uv run --project src/mcp-atlas mcp-atlas \
  --scorer score_claims.py --output-dir datasets/mcp-atlas
```

Pass `--dataset MCP-Atlas.parquet` to use a local file for offline generation.

The 362 Oracle answers ship with the adapter in `src/mcp-atlas/src/mcp_atlas/oracle-answers/`, one `TASK_ID.txt` per task. This copy is canonical. The generated tasks in the dataset PR and the parity upload carry the same answers. Pass `--oracle-dir` to use another directory, and `--require-oracle` to fail when a selected task has no answer.

## Comparison with Original Benchmark (Parity)

Parity runs the **same upstream agent on both sides**: the MCP Atlas TypeScript agent harness at upstream commit `a0b3c97`. Only the launcher differs.

- **Original side:** `parity/upstream_trial.py` starts a fresh fixed sandbox (the `sandbox` stage of the task environment, see Notes & Caveats) and the upstream harness for each task, then calls upstream `run_eval.run_one_task`.
- **Harbor side:** the Harbor agent `mcp_atlas.parity_agent:AtlasAgent` runs the same harness build and sandbox inside a Harbor trial.

Both sides use `deepseek-flash` (DeepSeek-V4.1-Flash) with thinking disabled, temperature 0, 4,096 output tokens, 256 turns, and 100 tool calls. Every agent and judge request passes through one gateway (`parity/gateway.py`), which applies these settings and logs the served `model` and `system_fingerprint` of each response. Both sides' final answers are graded by the same pinned upstream scorer with `deepseek-flash` as judge (`parity/score.py`). The Harbor verifier is disabled during parity so that both sides are graded by the identical offline call. The verifier itself is covered by the Oracle run.

The sample is the frozen 24-task parity split (`--split parity`, 6.6% of the 362 Oracle-verified tasks): 16 tasks need no credentials and 8 also use GitHub tools with a read-only token. Both sides use the same fixed sandbox (see Notes & Caveats). Each paired run executes both sides at the same time, one task at a time per side, after a six-task smoke stage.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| atlas-upstream@a0b3c97 | DeepSeek-V4.1-Flash (deepseek-flash) | Claim coverage (%) | 3 | 24 (6.6%) | 70.86 ± 2.80 | 69.39 ± 3.52 |
| atlas-upstream@a0b3c97 | DeepSeek-V4.1-Flash (deepseek-flash) | Pass rate at 50% coverage (%) | 3 | 24 (6.6%) | 73.61 ± 5.01 | 72.22 ± 6.05 |
| atlas-upstream@a0b3c97 | DeepSeek-V4.1-Flash (deepseek-flash) | Pass rate at 75% coverage (%) | 3 | 24 (6.6%) | 61.11 ± 2.78 | 61.11 ± 1.39 |

The run-score ranges overlap on all three metrics. Per-task MSEs were `0.0398` for claim coverage, `0.0602` for pass rate at 50%, and `0.0926` for pass rate at 75%, on a 0–1 scale. The runs used Harbor 0.26.0 (commit `3cb6273`) and the fixed sandbox on both sides, on 2026-12-16. Every agent and judge response on both sides reported model `deepseek-flash` and fingerprint `73542ed2c8053d571c85d712aa4ac397` (1,241 upstream agent calls, 1,251 Harbor agent calls, 570 judge calls). The DeepSeek API lists no dated model ID; its model list showed version badge `1214`. API cost, including the smoke stage and judging, was about US$1.91 at DeepSeek's published prices (most calls fell in peak hours). No tool server failed to load on either side, and the agents made 62 GitHub calls upstream and 59 in Harbor. No Harbor trial raised an exception or an `ApiError`; 8 Harbor trials stopped at the 100-call limit and were scored on their last message, as upstream does. One upstream trial hit the harness's 1,800-second limit and was retried once; both sides allow up to three retries.

[Raw run scores](parity_experiment.json) · [Original benchmark](https://github.com/scaleapi/mcp-atlas) · [Adapter PR](https://github.com/harbor-framework/adapters/pull/172)

Run artifacts (both parity sides, the 362-task Oracle job, and the Codex trials) are linked from [parity-experiments PR #371](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/371). The shared dataset is over Hugging Face's file limit, so they are hosted for now at [Rennyss/mcp-atlas-parity-experiments](https://huggingface.co/datasets/Rennyss/mcp-atlas-parity-experiments/tree/c05d1414e63e0c129ec46e5ffb52ccace09dc989/adapters/mcp-atlas) (snapshot `c05d141`).

### Reproduce the parity experiment

Prerequisites: Docker, Node.js 18 or later, `uv`, Harbor 0.26.0, a DeepSeek API key, and a read-only GitHub token for the eight GitHub-backed tasks.

```sh
git clone https://github.com/scaleapi/mcp-atlas.git
git -C mcp-atlas checkout a0b3c97962e5b5e5b5dd7c519cdd699e9804ac16
(cd mcp-atlas/services/agent-harness && npm ci && npm run build)

export ATLAS_UPSTREAM_DIR="$PWD/mcp-atlas"
export PARITY_PROVIDER_KEY=<DeepSeek API key>
export GITHUB_TOKEN=<read-only GitHub token>
bash src/mcp-atlas/parity/run_parity.sh            # smoke stage, then three paired runs
RUNS=0 bash src/mcp-atlas/parity/run_parity.sh     # six-task smoke stage only
```

Run from the adapters repository root. The script runs these steps:

1. Generates the parity tasks (`--split parity --public-agent-network`).
2. Starts the gateway on an address that Docker containers can reach (`PARITY_GATEWAY_HOST`, by default the host's primary IPv4 address).
3. Runs each stage on both sides.
4. Grades both sides.
5. Writes `scores.json`, with run arrays, mean ± sample SEM, range overlap, and per-task MSE, under `jobs/mcp-atlas-parity/<timestamp>/`.

It finishes by printing the model and fingerprint that served each side, from `usage.jsonl`. The GitHub token is passed only to the sandbox, never to the model. On the Harbor side it is copied into the trial and deleted when the agent starts.

To check the reported numbers without rerunning, recompute mean ± sample SEM and the range overlap from `original_runs` and `harbor_runs` in `parity_experiment.json`. The parity upload also contains every answer, grade, and response log.

### Standard-agent check

Separately from parity, Codex CLI `0.172.0` with `deepseek-flash` ran the six smoke-stage tasks in Harbor 0.26.0 (2026-12-16) on the fixed sandbox, to show the tasks also work with a standard agent. All six completed with no exceptions and successful MCP tool calls. The four tasks that need no credentials used the task's own sandbox and scored claim coverage 1.000, 0.929, 0.500, and 0.500. The two GitHub-backed tasks used an external fixed sandbox holding a read-only token (see Notes & Caveats), made successful GitHub calls, and both scored 1.000.

## Notes & Caveats

**Scope.** The default dataset and the registry contain the 362 tasks with a verified Oracle answer. The other 138 public tasks are left out because no answer passed screening. `--all-tasks` still generates all 500, without a solution for those 138.

<details>
<summary>The 138 tasks without an Oracle answer</summary>

- 93 tasks: the drafted answer did not earn full coverage from the screening judge: `6866d4d2eea665b355a8f8ab`, `686bdf0ca7f3bf48518a172b`, `686d2c79e1db37ea23ddda15`, `687b3f4e721b0fdbc8d0a79b`, `687ebf5ff5a578e0055a4560`, `6880e844943a73a8c5e412c1`, `68834223448b8fe04df2a592`, `6886306b5ed4da6b2c38117c`, `6886306b5ed4da6b2c381189`, `6886306b5ed4da6b2c3811a0`, `688a441c1a0d2e5c93853e76`, `688fb11183792b921381bd44`, `6890e7fd2516f66b0a628e5f`, `68925f01db31fe35560e3e8c`, `68925f01db31fe35560e3eaf`, `68925f01db31fe35560e3ec2`, `68940d8355faa0b720f0b482`, `68952adeba1c2ad4e6a5db40`, `68952adeba1c2ad4e6a5db5b`, `68952adeba1c2ad4e6a5db74`, `68952adeba1c2ad4e6a5db77`, `68952adeba1c2ad4e6a5db96`, `6896416f7b30e5d8ccd7c8b9`, `6896416f7b30e5d8ccd7c8d6`, `6896416f7b30e5d8ccd7c8e0`, `6896416f7b30e5d8ccd7c8e2`, `6896416f7b30e5d8ccd7c902`, `6897a6002b64a8c831efa2f6`, `6897a6002b64a8c831efa317`, `6897a6002b64a8c831efa32f`, `6897a6002b64a8c831efa335`, `68993ef3cf3e953b8ab83f8b`, `68993ef3cf3e953b8ab83faf`, `68993ef3cf3e953b8ab83fb0`, `68993ef3cf3e953b8ab83fb1`, `68993ef3cf3e953b8ab83fca`, `68993ef3cf3e953b8ab83fd1`, `68993ef3cf3e953b8ab83fd5`, `68993ef3cf3e953b8ab83fd7`, `68993ef3cf3e953b8ab83fdb`, `689a373e148a49f91233dfe8`, `689a373e148a49f91233e00c`, `689a373e148a49f91233e02b`, `689af4e653c3905e7b5b2588`, `689af4e653c3905e7b5b2593`, `689af4e653c3905e7b5b25a1`, `689af4e653c3905e7b5b25b0`, `689af4e653c3905e7b5b25b6`, `689af4e653c3905e7b5b25b9`, `689af4e653c3905e7b5b25ca`, `689bd255c0422b257e7dfca5`, `689bd255c0422b257e7dfcb1`, `689bd255c0422b257e7dfcc2`, `689bd255c0422b257e7dfcc4`, `689bd255c0422b257e7dfcc7`, `689bd255c0422b257e7dfcc9`, `689bd255c0422b257e7dfcd5`, `689bd255c0422b257e7dfcd7`, `689bd255c0422b257e7dfcde`, `689bd255c0422b257e7dfce7`, `689bd255c0422b257e7dfcf4`, `689bd255c0422b257e7dfd00`, `689cd6f8522029b7ad7b1fdc`, `689cd6f8522029b7ad7b1ff9`, `689cd6f8522029b7ad7b2003`, `689cd6f8522029b7ad7b2008`, `689cd6f8522029b7ad7b2013`, `689cd6f8522029b7ad7b201e`, `689cd6f8522029b7ad7b2034`, `689cd6f8522029b7ad7b2039`, `689cd6f8522029b7ad7b203a`, `689cd6f8522029b7ad7b203e`, `689e0b1d9c8e2ac413c1f208`, `689e0b1d9c8e2ac413c1f20f`, `689e0b1d9c8e2ac413c1f23b`, `689e0b1d9c8e2ac413c1f242`, `689f4d693e212e8ef33906f6`, `689f4d693e212e8ef3390708`, `689f4d693e212e8ef3390710`, `689f4d693e212e8ef339071f`, `689f4d693e212e8ef3390720`, `689f4d693e212e8ef339073a`, `689f4d693e212e8ef3390748`, `68a398aa2f58036e8d45edd3`, `68a398aa2f58036e8d45edd4`, `68a398aa2f58036e8d45eddf`, `68a398aa2f58036e8d45ede8`, `68a398aa2f58036e8d45edf4`, `68a398aa2f58036e8d45ee00`, `68a398aa2f58036e8d45ee03`, `68a398aa2f58036e8d45ee21`, `68a398aa2f58036e8d45ee26`, `68a398aa2f58036e8d45ee28`
- 43 tasks: the answer earned full coverage, but at least one claim was not backed by a supplied tool output: `6886306b5ed4da6b2c3811aa`, `688706e2ca6b3308497106fc`, `688fb11183792b921381bd1e`, `6890e7fd2516f66b0a628e6f`, `68925f01db31fe35560e3e70`, `68925f01db31fe35560e3e85`, `68925f01db31fe35560e3e9d`, `68940d8355faa0b720f0b478`, `68940d8355faa0b720f0b481`, `68940d8355faa0b720f0b4aa`, `68952adeba1c2ad4e6a5db37`, `6896416f7b30e5d8ccd7c8be`, `6896416f7b30e5d8ccd7c901`, `6896416f7b30e5d8ccd7c909`, `6897a6002b64a8c831efa2e7`, `68993ef3cf3e953b8ab83f90`, `68993ef3cf3e953b8ab83fbd`, `68993ef3cf3e953b8ab83fc4`, `689a373e148a49f91233e004`, `689a373e148a49f91233e01a`, `689a373e148a49f91233e029`, `689af4e653c3905e7b5b2572`, `689af4e653c3905e7b5b2581`, `689af4e653c3905e7b5b258a`, `689af4e653c3905e7b5b258e`, `689af4e653c3905e7b5b25bd`, `689bd255c0422b257e7dfcae`, `689bd255c0422b257e7dfcb5`, `689bd255c0422b257e7dfcbc`, `689bd255c0422b257e7dfcbe`, `689bd255c0422b257e7dfcf3`, `689bd255c0422b257e7dfd04`, `689bd255c0422b257e7dfd05`, `689bd255c0422b257e7dfd07`, `689cd6f8522029b7ad7b1fe0`, `689cd6f8522029b7ad7b1fe3`, `689cd6f8522029b7ad7b2030`, `689e0b1d9c8e2ac413c1f200`, `689e0b1d9c8e2ac413c1f211`, `689f4d693e212e8ef33906f7`, `689f4d693e212e8ef339070a`, `68a398aa2f58036e8d45eddc`, `68a398aa2f58036e8d45edfb`
- 2 tasks: the screening scorer did not return a grade: `688ba1b3e95696e72dd93e92`, `68952adeba1c2ad4e6a5db51`

</details>

**Judge.** Upstream defaults to `gemini/gemini-3.1-pro-preview` as the claim judge. The Oracle and parity runs here use `deepseek-flash`, the same model as the parity agent. Both sides of parity share the judge, so the comparison is fair, but absolute scores are not comparable with Gemini-judged results. The judge runs at temperature 0, yet its grades still vary slightly between calls, so a single trial can occasionally lose half a point on a claim.

**Variance.** With 24 tasks, a few tasks that flip between `0` and `1` across runs dominate the per-task MSE. The run-score ranges overlap on every metric.

**Sandbox fix.** The upstream sandbox image `ghcr.io/scaleapi/mcp-atlas:1.2.8` installs several tool servers when they launch. Today its Python servers pull version 2.x of the MCP Python SDK (`mcp` on PyPI, released after the image), which removed APIs they import, and the two servers fetched from GitHub through `npx` (`github`, `weather`) fail in npm. In the unmodified image, at least 12 servers therefore never load: `arxiv`, `calculator`, `cli-mcp-server`, `ddg-search`, `fetch`, `git`, `github`, `osm-mcp-server`, `oxylabs`, `pubmed`, `weather`, and `weather-data`. The task environment builds on a `sandbox` stage that caps `mcp<2` for those Python servers and builds `github` and `weather` at their pinned commits (`environment/sandbox-fix/fix_servers.py`). Server versions are unchanged. Upstream has not released a fix yet; the open upstream PR [scaleapi/mcp-atlas#121](https://github.com/scaleapi/mcp-atlas/pull/121) proposes the same `mcp<2` pin, but not a fix for the npm servers. With the fix, every server tested loads except those that need credentials. Parity runs the original side on the same `sandbox` stage. The earlier parity runs used the unmodified image on both sides, so they compared the same reduced tool set and made no GitHub call.

**Credentials.** 29 of the 362 tasks enable only tool servers that need no key. The other 333 enable at least one server that needs a credential (tasks per server): `github` 101 (`GITHUB_TOKEN`), `oxylabs` 68, `mongodb` 66 (connection string), `airtable` 59, `exa` 56, `national-parks` 52, `notion` 51, `weather-data` 51, `alchemy` 47, `brave-search` 47, `e2b-server` 47, `slack` 39, `twelvedata` 39, `lara-translate` 36, `google-workspace` 32, and `google-maps` 28. The sandbox inside a task has no keys, so those tools fail when called (most of the servers still start). A task's enabled tools can include ones its answer does not need. To supply keys, use an external sandbox as described below. The upstream sandbox README lists each variable.

**Live answers.** With network access, tools such as Wikipedia, WHOIS, and the museum APIs return current data, which can drift from the recorded ground truth. Upstream has the same limitation.

**Free-text answers.** `tests/judge.py` sends the agent's free-text answer to an LLM judge with the upstream prompt unchanged, so an answer could include text that tries to steer the judge. This comes from upstream; inspect answers when a score looks suspicious.

**LLM-built Oracle.** The Oracle answers were drafted by an LLM from the reference claims and tool evidence, then kept only when an LLM judge gave full credit. An Oracle pass therefore shows that the verifier and judge accept a correct answer, and it depends on the judge: 8 answers needed an explicit restatement of a claim for `deepseek-flash`.


In the upstream-agent wrapper, a run that hits the turn or tool-call limit is scored on its last message, as in upstream `run_eval.py`. Model or API errors reported by the harness are saved to `atlas-errors.json` and raised as `ApiError`, which Harbor retries and does not score. Upstream instead scores whatever answer such a run produced.

Generated tasks give the agent public network access by default, because the agent calls its model API and the live MCP tools from inside the task container. Pass `--agent-host` once per host to restrict agent traffic to an allowlist, or `--offline-agent` for no agent network (enough for Oracle replay only). Use `--judge-host` to restrict verifier traffic to the judge.

For credentialed tools, run the fixed sandbox (`docker build --target sandbox` on a task's `environment/` folder) or the upstream Atlas sandbox, with the required credentials and fixtures. Set `MCP_ATLAS_SANDBOX_URL` and `MCP_ATLAS_SANDBOX_TOKEN` in Harbor, and allow the sandbox host when generating tasks. For GitHub, set `GITHUB_TOKEN` in the sandbox. The adapter filters discovery and calls by the task allowlist. Live tool coverage beyond the tested tasks remains open. [Upstream sandbox setup](https://github.com/scaleapi/mcp-atlas/blob/main/services/agent-environment/README.md)

## Installation / Prerequisites

Use Python 3.12, `uv`, and Docker on Linux amd64, with Harbor 0.26.0 or later.

## Troubleshooting

If a required tool is missing, check `/tmp/mcp-atlas/sandbox.log` in the agent container. Most failures come from servers that install dependencies at launch; `environment/sandbox-fix/fix_servers.py` lists the servers it adjusts.

A trial stays unscored if the judge fails to grade every claim. Check verifier connectivity and the Docker egress proxy if responses disconnect. In the local runs, a 90-second proxy response deadline resolved the remaining disconnects while retaining the judge allowlist.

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
