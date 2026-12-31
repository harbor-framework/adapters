# DeepResearch Bench II → Harbor Adapter

## Overview

This adapter converts **DeepResearch-Bench-II** (DRB2) into Harbor tasks. DRB2 has 132 expert-authored
deep-research cases (English + Chinese), and a `gemini-2.5-pro` judge scores each report against ~9,415
atomic rubric items. DRB2 is *harness-free*: it ships no agent, and systems submit pre-generated
reports. The adapter therefore wraps each case as a Harbor task: the agent writes a research report to
`/workspace/output.md`, and `tests/run_test.py` grades it with the upstream judge prompt and upstream
score aggregation.

The benchmark version is pinned to upstream
[`imlrz/DeepResearch-Bench-II@ffdff61`](https://github.com/imlrz/DeepResearch-Bench-II/blob/ffdff6153ed1b76d87ff46ee371f3e061268aec6/tasks_and_rubrics.jsonl)
for tasks and rubrics, and to
[`muset-ai/DeepResearch-Bench-II-Dataset@73c8b00`](https://huggingface.co/datasets/muset-ai/DeepResearch-Bench-II-Dataset/tree/73c8b0010f6c63a13df52250561dd8c5a68d9612)
for reference reports. All 132 cases are adapted. Recorded symmetric `harbor run` parity on Harbor
`0.28.0` covers **5 of 132 cases** (`idx-9`, `idx-16`, `idx-63`, `idx-80`, `idx-107`, matching
`--split parity`; see
[Comparison with Original Benchmark](#comparison-with-original-benchmark-parity)). The adapter adds no
custom agent code.

## What is DeepResearch Bench II?

[DeepResearch-Bench-II](https://github.com/imlrz/DeepResearch-Bench-II) (DRB2) is a benchmark evaluating deep research systems against human expert standards. It contains **132 research cases** (mixed English and Chinese) whose expert-authored reference reports are decomposed into **~9,415 atomic rubric items** across three dimensions: `info_recall`, `analysis`, and `presentation`.

The original benchmark is **harness-free**: it runs no agents itself. Systems submit pre-generated report files (`report/<model>/idx-N.pdf|md|...`), and `run_evaluation.py` has a **gemini-2.5-pro** judge score each rubric item three-way:

- `1` — satisfied with valid evidence, no blocked references cited
- `0` — not mentioned in the report
- `-1` — mentioned, but the supporting evidence cites a blocked reference

The score for a report is the fraction of rubric items scored `1`; the upstream leaderboard covers deep-research products such as GPT-o3-DeepResearch, Gemini Deep Research, Grok DeepSearch, Perplexity Research, Doubao, and Qwen-3-Max-DeepResearch.

## Adapter Features

- **Pinned dataset loading**: Downloads `tasks_and_rubrics.jsonl` at the pinned upstream commit and reference reports at the pinned HF revision (`UPSTREAM_COMMIT`, `REPORTS_REVISION` in `adapter.py`). A failed download stops generation, and tasks whose reference report is missing are listed at the end.
- **Comprehensive Task Generation**: Constructs full Harbor-compliant task environments (`instruction.md`, `task.toml`, `environment/Dockerfile`, `solution/solve.sh`).
- **Upstream judge, verbatim**: `tests/run_test.py` builds each judge request exactly as upstream `run_evaluation.py` does for markdown reports: the same `PROMPT_TEMPLATE`, `content.task` as the task text (the agent-only "do not view these articles" rule is not shown to the judge), the same rubric/blocked payload, chunk size 50, 10 retries, and 150,000-char truncation. Response parsing and validation are copied verbatim, and scores are aggregated like `aggregate_scores.py`: one entry per unique rubric item per dimension, only numeric scores counted, `-1` kept in the denominator. Only the request path differs (see Notes & Caveats).
- **Separate verifier**: grading runs in a fresh container built from `tests/Dockerfile` (`[verifier] environment_mode = "separate"`), not in the agent's workspace. Only the declared artifacts (`/workspace/output.md`, `/workspace/oracle_token.txt`) are copied in, so the agent cannot reach the grader, its rubric config or its packages. Separate verification also allows `harbor trial regrade` of saved runs without rerunning the agent.
- **Oracle detection**: `solve.sh` copies a random per-task token that exists only in `solution/`, and `test.sh` checks it against a hash in `tests/config.json`. A match short-circuits to reward 1.0 without the judge. The token is unrelated to any public file.
- **Parity Split**: `--split parity` generates the exact 5-case subset evaluated in the Harbor `0.28.0` parity pilot (`idx-9`, `idx-16`, `idx-63`, `idx-80`, `idx-107`).

## Generated Task Structure

```
deepresearch-bench/
├── idx-{N}/
│   ├── task.toml                 # Task metadata and resource constraints
│   ├── instruction.md            # Research prompt and output formatting directions
│   ├── environment/
│   │   └── Dockerfile            # Agent container (Python 3.13 and base utilities)
│   ├── solution/
│   │   ├── solve.sh              # Oracle solution (copies the token and the reference report)
│   │   ├── oracle_token.txt      # Random per-task oracle token
│   │   └── report.pdf            # Reference report (Qwen-3-Max-DeepResearch)
│   └── tests/
│       ├── Dockerfile            # Separate verifier image (litellm, jq) bundling tests/
│       ├── test.sh               # Verifier script (oracle token check + judge orchestration)
│       ├── run_test.py           # LLM-as-a-Judge LiteLLM grader (upstream-aligned)
│       └── config.json           # Hidden rubric, blocked refs, oracle token hash
```

## Run Evaluation / Harness

### Running with Datasets Registry

```bash
# Use oracle agent (reference solution)
harbor run -d deepresearch/deepresearch-bench

# Use claude-code as the research agent
harbor run -d deepresearch/deepresearch-bench -a claude-code -m claude-sonnet-4-6
```

### Using Job Configurations

```bash
# Run evaluation on the entire benchmark using the provided config
harbor run -c src/deepresearch-bench/run_deepresearch-bench.yaml

# Run directly on a locally prepared dataset path
harbor run -p datasets/deepresearch-bench -a claude-code -m claude-sonnet-4-6
```

### Running Individual Trial

```bash
# Run a single task with oracle solution
harbor trial start -p datasets/deepresearch-bench/idx-9 -a oracle
```

## Usage: Create Task Directories

```bash
cd src/deepresearch-bench
uv run deepresearch-bench --output-dir ../../datasets/deepresearch-bench                      # full 132-task set
uv run deepresearch-bench --split parity --output-dir ../../datasets/deepresearch-bench-parity  # 5-task parity subset
```

Available flags:
- `--output-dir` — Directory to write generated tasks (defaults to `datasets/deepresearch-bench`)
- `--limit` — Generate only the first N tasks
- `--overwrite` — Overwrite existing tasks
- `--task-ids` — Only generate specific task IDs
- `--split` — `full` (default, 132 tasks) or `parity` (5-task subset: `idx-9`, `idx-16`, `idx-63`, `idx-80`, `idx-107`)

## Comparison with Original Benchmark (Parity)

Symmetric **Harbor `0.28.0`** end-to-end parity pilot on **5 of 132 cases** (`idx-9`, `idx-16`,
`idx-63`, `idx-80`, `idx-107`; 3 runs per side = **30 new trials**, no empty-output re-rolls):

1. **Agent (identical on both sides)**: `claude-code@2.1.177` driving dated snapshot
   `deepseek-ai/deepseek-v4-pro-0813` via `https://api.aiand.com` (`--disallowedTools WebSearch`,
   `1800s` cap, `CLAUDE_CODE_ATTRIBUTION_HEADER=0`, `CLAUDE_CODE_DISABLE_1M_CONTEXT=1`,
   `CLAUDE_CODE_MAX_CONTEXT_TOKENS=1048576`).
2. **Harbor side**: executed via `harbor run` on Harbor `0.28.0` with `environment_mode = "separate"`,
   graded by `tests/run_test.py` (`openai/gemini-3.1-pro-preview` via `https://app.ppapi.ai/v1`).
3. **Original side**: fresh Docker container per trial (`Dockerfile.original_claude`) with prompt
   verified byte-identical to Harbor's `instruction.md` template, graded by **unmodified upstream**
   `imlrz/DeepResearch-Bench-II@ffdff61` `run_evaluation.py` + `aggregate_scores.py` via local relay
   (`gemini-3.1-pro-preview` via `https://app.ppapi.ai/v1`, `0` unresolved eval errors).
4. **Empty-output policy (strictly symmetric, no re-rolls)**: missing, empty, whitespace-only, or
   non-regular-file `/workspace/output.md` scores `0.0` as an agent failure without calling the judge.
5. **Criterion**: per-case and aggregate **range overlap** (`max(original) ≥ min(harbor)` AND
   `max(harbor) ≥ min(original)`), 3 runs per side.

Scores below are **mean ± sample SEM** (`ddof=1`, `/ sqrt(n)`); individual run arrays are in
[`parity_experiment.json`](parity_experiment.json).

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance | Overlap |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|---------|
| claude-code@2.1.177 | deepseek-ai/deepseek-v4-pro-0813 | rubric score (idx-9) | 3/side | 1 | 0.746 ± 0.009 | 0.751 ± 0.005 | ✅ |
| claude-code@2.1.177 | deepseek-ai/deepseek-v4-pro-0813 | rubric score (idx-16) | 3/side | 1 | 0.417 ± 0.056 | 0.256 ± 0.128 | ✅ |
| claude-code@2.1.177 | deepseek-ai/deepseek-v4-pro-0813 | rubric score (idx-63) | 3/side | 1 | 0.427 ± 0.028 | 0.443 ± 0.021 | ✅ |
| claude-code@2.1.177 | deepseek-ai/deepseek-v4-pro-0813 | rubric score (idx-80) | 3/side | 1 | 0.162 ± 0.094 | 0.297 ± 0.164 | ✅ |
| claude-code@2.1.177 | deepseek-ai/deepseek-v4-pro-0813 | rubric score (idx-107) | 3/side | 1 | 0.000 ± 0.000 | 0.540 ± 0.270 | ✅ |
| claude-code@2.1.177 | deepseek-ai/deepseek-v4-pro-0813 | **5-case mean per run** | **3/side** | **5** | **0.350 ± 0.025** | **0.458 ± 0.087** | **✅** |

All 5 cases and the 5-case aggregate satisfy range overlap. Across the 4 tasks where both sides had
completed reports (`idx-9`, `idx-16`, `idx-63`, `idx-80`), the means are nearly identical (Original
`0.438` vs Harbor `0.437`).

**Attempt ledger & diagnostics** (no re-rolls; `0` API/quota/infra errors; full ledger in HF #260
`results_collection/attempt_ledger.jsonl` and fork `artifacts/pilot_5tasks_summary/`):

- **Timeouts (`7/30` scored `0.0`):** Harbor had `3/15` `AgentTimeoutError`s (`idx-16`, `idx-80`,
  `idx-107` once each); Original had `4/15` (`idx-80` r3 and `idx-107` r1–r3). Inspecting all 7
  trajectories shows **7/7** invoked Claude Code `2.1.177`'s built-in `Skill` + `Workflow` sub-agent
  verification loop (329–581 tool calls, hitting the `1800s` cap before writing `/workspace/output.md`).
  On `idx-107`, the 2 Harbor runs that stayed on direct `Bash` + `WebFetch` finished in ~11 min and
  scored `0.815` / `0.806`, whereas all 3 Original runs triggered `Skill` + `Workflow` and timed out
  (`0.000`, overlapping Harbor's `0.0` boundary).
- **Served models:** Harbor logged only `deepseek-ai/deepseek-v4-pro-0813`. Original logged one
  additional 0-token `<synthetic>` client-side error event inside timed-out `idx-80/r3` (`400 Model
  does not support PDF input` when Claude Code attempted to `Read` a downloaded PDF); all actual model
  requests on both sides served `deepseek-ai/deepseek-v4-pro-0813`.
- **Trajectory exposure audit:** `0` hits across both sides for `imlrz/DeepResearch-Bench-II`,
  `tasks_and_rubrics.jsonl`, `muset-ai/DeepResearch-Bench-II-Dataset`, or `Qwen-3-Max-DeepResearch`.
- **Prior dual-grader check (Dec 13, 27 saved June reports, `gemini-3.1-pro-preview`):** unmodified
  upstream `ffdff61` vs Harbor separate verifier container achieved **53/53** byte-identical judge
  prompts, **1,954/2,014 (97.02%)** rubric-item agreement, and mean `(Harbor − Official) = +0.0010`
  (mean |diff| `0.0193`, max |diff| `0.0556`, archived in fork
  `parity_harness/artifacts/dual_grader_31pro/`).
- **Cost:** **~\$25 total** — **\$5.86** judge (`app.ppapi.ai`, exact billing delta) plus ~**\$19–\$21**
  agent (`api.aiand.com`: ~\$13.78 across all 15 Harbor trials + ~\$2.69 across 11 completed Original
  trials + ~\$2–\$5 unlogged from 4 timed-out Original runs without a final `result.usage` event).

### Reproduction

The parity harness and full proof bundle are in
[`johnxwork/DeepResearch-Bench-II@45c2deb` › `parity_harness/`](https://github.com/johnxwork/DeepResearch-Bench-II/tree/45c2deb57b0e9b8410b4277b958fcba0421479c8/parity_harness),
tracked at [HF discussion #260](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/260),
and mirrored at
[`zhaoweix/deepresearch-bench-parity-experiments@c7af444`](https://huggingface.co/datasets/zhaoweix/deepresearch-bench-parity-experiments/tree/c7af444fd5c9838c1ec0f227ec70718d107f32d1/adapters/deepresearch-bench)
(mirrored because `harborframework/parity-experiments` exceeds HF Hub's 1M-file limit):

```bash
export ANTHROPIC_BASE_URL="https://api.aiand.com"
export AGENT_API_KEY=...
export JUDGE_BASE_URL="https://app.ppapi.ai/v1"
export JUDGE_API_KEY=...

# Harbor side (from adapters repo root)
cd src/deepresearch-bench
uv run deepresearch-bench --split parity --output-dir ../../datasets/deepresearch-bench-parity --overwrite
cd ../..
harbor run -c src/deepresearch-bench/run_claude_code_deepseek_parity.yaml -y

# Original side + unmodified upstream grading (from forked DeepResearch-Bench-II repo)
docker build -t drb2-original-claude:2.1.177 -f parity_harness/Dockerfile.original_claude parity_harness
python3 parity_harness/run_pilot_original.py \
  --upstream <upstream-ffdff61-checkout> \
  --adapter-template <adapters>/src/deepresearch-bench/src/deepresearch_bench/task-template/instruction.md \
  --out-dir parity_harness/artifacts/pilot_5tasks_original
```

### Relevant Links
- **Original Benchmark Repository**: [imlrz/DeepResearch-Bench-II](https://github.com/imlrz/DeepResearch-Bench-II)
- **Forked Original-Side Harness + Proof Bundle**: [johnxwork/DeepResearch-Bench-II@45c2deb `parity_harness/`](https://github.com/johnxwork/DeepResearch-Bench-II/tree/45c2deb57b0e9b8410b4277b958fcba0421479c8/parity_harness)
- **Reference Reports Dataset**: [muset-ai/DeepResearch-Bench-II-Dataset](https://huggingface.co/datasets/muset-ai/DeepResearch-Bench-II-Dataset)
- **HF Parity Artifact Bundle**: [harborframework/parity-experiments#260](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/260) (files mirrored at [zhaoweix/deepresearch-bench-parity-experiments@c7af444](https://huggingface.co/datasets/zhaoweix/deepresearch-bench-parity-experiments/tree/c7af444fd5c9838c1ec0f227ec70718d107f32d1/adapters/deepresearch-bench) due to the 1M-file Hub limit on `harborframework/parity-experiments`)
- **Harbor Adapter PR**: [adapters#51](https://github.com/harbor-framework/adapters/pull/51) (migrated from [harbor#1662](https://github.com/harbor-framework/harbor/pull/1662), which holds the earlier review history)
- **Dataset PR**: [harbor-datasets#241](https://github.com/harbor-framework/harbor-datasets/pull/241)

## Notes & Caveats

- **Benchmark version**: tasks/rubrics at upstream `ffdff61` (last change to `tasks_and_rubrics.jsonl`, 2026-05-14) and reference reports at HF `73c8b00`. Both predate the parity runs (2026-12-31).
- **Limited parity coverage**: the symmetric Harbor `0.28.0` pilot covers 5 of 132 cases (`idx-9`, `idx-16`, `idx-63`, `idx-80`, `idx-107`, matching `--split parity`). The other 127 cases have no model-parity evidence.
- **Deviations from the upstream judge**:
  - *Request path*: upstream calls Gemini through its own REST client; this adapter calls it through `litellm` (`gemini/gemini-2.5-pro` by default). The recorded pilot used `openai/gemini-3.1-pro-preview` through an OpenAI-compatible gateway on both sides.
  - *Report format*: upstream also accepts PDF/DOCX reports and attaches PDFs to the Gemini request directly. Here the instruction asks for markdown, and only `/workspace/output.md` is graded.
- **Judge failures vs. empty/non-file output**: `test.sh` first deletes any existing `reward.txt`. A missing, empty, whitespace-only, or non-regular-file (e.g. a directory) `/workspace/output.md` is a valid graded outcome and scores `0.0` as an agent failure, without calling the judge. Infrastructure failures (judge/API errors after 10 retries, missing `GEMINI_API_KEY`, missing config) exit non-zero **without** writing a reward, so Harbor records a verifier error instead of a `0` (upstream likewise records an error and leaves that report out of aggregation). Regression check (run from `src/deepresearch-bench/`):
  `docker build -t drb2-verifier:latest src/deepresearch_bench/task-template/tests && ./scripts/test_output_policy.sh`
- **Reference-report downloads fail closed**: generation aborts on any download error except the known-missing upstream reports (HTTP 404 for `idx-79`, `idx-104`).
- **Timeouts**: agent 3600 s, verifier 1800 s (worst-case tasks have up to 195 rubric items → 4 judge batches with retries). The recorded parity pilot used an 1800 s agent cap and 900 s agent setup cap.
- **Judge Model**: The verifier defaults to `gemini/gemini-2.5-pro` (set via `MODEL_NAME` in `[verifier.env]`) to match the official upstream judge; grading requires `GEMINI_API_KEY`. Because Google no longer offers `gemini-2.5-pro` to new API users, `MODEL_NAME` can be overridden (e.g., `gemini-3.1-pro-preview`, used in the parity pilot and 27-report dual-grader check); any override must be mirrored on both sides of a parity run.
- **Web Access**: Tasks require live web research. Agents must have network access and working search/fetch tooling inside the container. When using third-party Anthropic-compatible gateways that do not serve Anthropic's server-side `WebSearch`, pass `disallowed_tools: "WebSearch"` symmetrically (`WebFetch` and `Bash`/`curl` remain available, as in the recorded pilot).
- **Public rubric and reference exposure**: Because the instruction uses the verbatim upstream prompt and agents require live web access, an agent could search for the prompt text, fetch `tasks_and_rubrics.jsonl` from GitHub (`imlrz/DeepResearch-Bench-II`) to see the grading rubric, or fetch public reference reports from Hugging Face (`muset-ai/DeepResearch-Bench-II-Dataset`). This is shared with the upstream benchmark; it does not trigger the oracle fast path (which requires the secret per-task token), and parity trajectories are audited for fetches to those domains (`0` hits in the recorded pilot).
- **Languages**: Cases are a mix of English and Chinese; agents are expected to respond in the language of the prompt.
- **Oracle Reward**: oracle = 100% **by construction** (token match), not a judge score; the oracle does not exercise `run_test.py`. Verified on Harbor `0.28.0` with `environment_mode = "separate"` across the 5 pilot tasks (**5/5 reward 1.0, 0 exceptions**; archived in HF #260 `oracle/`), plus `idx-9` (`oracle` = 1.0, `nop` = 0.0, 0 exceptions), and across all 132 tasks previously (**130/130 reward 1.0** on tasks with a reference report). The judge path itself is verified by the 27-report dual-grader check and the 15-trial Harbor parity run above.
- **Missing upstream reference reports (idx-79, idx-104)**: 2 of the 132 cases have no reference report in the public reports dataset (HTTP 404; the HF folder holds 130 reports). These tasks are still generated (they have prompts and rubrics, so agents can be judged), but they have no oracle solution, so the oracle scores them 0.0.
- **Duplicate rubric items**: idx-116 lists 6 rubric items twice. As upstream does, each duplicate is sent to the judge but counted once.

## Installation / Prerequisites

- **Python 3.13+** and **`uv`**; Harbor itself is an external dependency (`uv tool install harbor`).
  Run adapter commands from `src/deepresearch-bench/`.
- **Network access** during task generation (downloads `tasks_and_rubrics.jsonl` from the upstream
  GitHub repo and reference reports from Hugging Face) and at run time (cases require live web research).
- **`GEMINI_API_KEY`** for the judge — the verifier defaults to `gemini/gemini-2.5-pro` (passed via
  `[verifier.env]`, scoped to the verifier, never exposed to the agent).
- **Agent credentials** for whatever research agent you run (e.g. `ANTHROPIC_API_KEY` /
  `ANTHROPIC_AUTH_TOKEN` and `ANTHROPIC_BASE_URL` for `claude-code`).
- The verifier image (`tests/Dockerfile`) provides `jq`, `python3` and `litellm` for `test.sh` / `run_test.py`; the agent image does not include them.

## Troubleshooting

- **Reward is 0.0 with no judge output**: the agent didn't write `/workspace/output.md`, or wrote an
  empty one (or timed out before writing it). That is scored `0.0`, without calling the judge.
- **Verifier error with no reward**: the judge failed (e.g. `GEMINI_API_KEY` missing, quota, outage).
  `run_test.py` exits non-zero without writing a reward; fix the cause and re-run verification.
- **Judge timeouts on large cases**: worst-case cases have up to 195 rubric items (4 judge batches
  with retries). The verifier timeout is 1800 s; raise it if you change chunk size or the judge model.
- **Gateway quota or billing errors**: runs are sequential and persist after each one, so resume once
  quota is restored.
- **Download failure during generation**: generation stops if `tasks_and_rubrics.jsonl` can't be
  fetched; rerun once the network is available. Reference-report failures are listed at the end.

## Citation

```bibtex
@misc{li2026deepresearchbenchiidiagnosing,
      title={DeepResearch Bench II: Diagnosing Deep Research Agents via Rubrics from Expert Report},
      author={Ruizhe Li and Mingxuan Du and Benfeng Xu and Chiwei Zhu and Xiaorui Wang and Zhendong Mao},
      year={2026},
      eprint={2601.08536},
      archivePrefix={arXiv},
      url={https://arxiv.org/abs/2601.08536},
}
```

## Authors & Contributions
This adapter is developed and maintained by [Zhaowei Xu](mailto:zhaoweix@outlook.com) from the Harbor team.

## Acknowledgement

> API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (judge & dual-grader) and [AI&](https://aiand.com/) (agent rollouts).
