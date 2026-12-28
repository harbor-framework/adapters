## DRACO → Harbor Adapter

## Overview

This adapter converts **DRACO** ([Zhong et al., 2026](https://arxiv.org/abs/2602.11685)) from Perplexity into Harbor task format. DRACO (Deep Research Accuracy, Completeness, and Objectivity) evaluates deep research agents on complex, open-ended research requests, grading each long-form response against expert-written, weighted rubric criteria with an LLM judge.

- **Source**: [perplexity-ai/draco](https://huggingface.co/datasets/perplexity-ai/draco) on HuggingFace (MIT), revision `ce076749`; grader library [paper-instruments/rubric](https://github.com/paper-instruments/rubric) (MIT, formerly `The-LLM-Data-Company/rubric`, the repository the paper links to), commit `eb0755a`.
- **Split**: a single split of 100 queries with 3,934 rubric criteria (16–77 per query, 415 with negative weight).
- **Domains**: Finance (20), Shopping/Product Comparison (16), Academic (12), Technology (10), General Knowledge (9), UX Design (9), Law (6), Medicine (6), Needle in a Haystack (6), Personalized Assistant (6).
- **Task type**: open-ended web research producing a Markdown report, graded by LLM-as-a-judge.
- **This adapter produces 100 tasks**, one per upstream `id`, with no exclusions.
- **Main adaptation**: the upstream query is passed through verbatim, with a short suffix telling the agent to write its report to `/app/report.md`. Upstream graded responses that deep research systems produced outside any harness, so it defines no agent prompt for the benchmark itself.

## What is DRACO?

DRACO is a benchmark of 100 deep research tasks sampled from real Perplexity Deep Research queries, reformulated and filtered to remove personal information and to keep only genuinely hard requests. Each task comes with a rubric written and validated by 26 domain experts (medical professionals, attorneys, financial analysts, software engineers, designers) through multi-stage review and a saturation test. Criteria are grouped into four axes: Factual Accuracy, Breadth and Depth of Analysis, Presentation Quality, and Citation Quality. Each criterion has an integer weight; positive weights reward desirable content, negative weights (from −5 down to −500 for dangerous medical advice) penalize errors.

The original metric is the **normalized score**. An LLM judge (Gemini-3-Pro in the paper) receives the query, the response and one criterion at a time and returns MET or UNMET. The score is

```
normalized = clamp( Σ (weight_i × met_i) / Σ (positive weights), 0, 1 )
```

A MET negative criterion lowers the score. The benchmark score is the mean normalized score across tasks. The paper also reports a pass rate (positive criteria MET and negative criteria UNMET, unweighted). With the Gemini-3-Pro judge, the best system in the paper (Perplexity Deep Research on Opus 4.6) reaches 70.5%.

## Adapter Features

- Loads the dataset from a pinned HuggingFace revision (or a local `--data-file`), so tasks and task names are reproducible.
- Stable task IDs: each task directory and name uses the upstream `id` (`perplexity-ai/draco__<id>`).
- Domain, rubric slug and criterion counts (`domain`, `rubric_id`, `n_criteria`, `n_negative_criteria`) are stored in `task.toml` `[metadata]` for slicing results.
- The verifier calls the official grader library rather than re-implementing it:
  - `PerCriterionGrader` with its default system prompt and user prompt template, which match the paper's Appendix C.5 grading prompt
  - one judge call per criterion with the query, the report and the criterion type (positive or negative), binary MET / UNMET verdicts
  - the library's own aggregation for the normalized score, including the clamp to [0, 1]
  - the judge is asked for the library's `PerCriterionOutput` JSON schema, as the library's reference generate function does
- Judge defaults use the validated paper GPT-5.2 configuration (Table 15/16): `openai/gpt-5.2-2025-12-11`, reasoning effort `none` (`JUDGE_REASONING_EFFORT=none`), temperature `0` (`JUDGE_TEMPERATURE=0`). To use the paper's primary Gemini-3-Pro configuration (Table 16), set `JUDGE_MODEL=gemini/gemini-3-pro-preview`, `JUDGE_TEMPERATURE=0.2`, `JUDGE_REASONING_EFFORT=low`. Any LiteLLM-supported judge can be used via `JUDGE_MODEL`, with optional `JUDGE_API_BASE` / `JUDGE_API_KEY` for proxies and `JUDGE_API_VERSION` for Azure-style gateways (`JUDGE_MODEL=azure/<deployment>`).
- Per-criterion verdicts and judge explanations are written to `/logs/verifier/rubric_results.jsonl`. `/logs/verifier/summary.json` records the normalized score, raw weighted score, pass rate, per-axis scores, the judge settings, and the model names the endpoint reported (`judge_models_served`), since a gateway may route a requested name to a different model.
- The verifier runs in its own container (`environment_mode = "separate"`), built from `tests/Dockerfile`. Only `/app/report.md` is copied over from the agent's container, so the agent never sees the rubric, the grader library or the judge client and cannot tamper with them. A symlinked or non-UTF-8 report counts as missing.

## Generated Task Structure

```
draco/
├── {id}/
│   ├── task.toml                 # Task config; domain and rubric stats in [metadata]; judge env in [verifier.env]
│   ├── instruction.md            # Upstream query + output location (/app/report.md)
│   ├── environment/
│   │   └── Dockerfile            # Agent image: python:3.12-slim + curl
│   ├── solution/
│   │   ├── solve.sh              # Copies report.md to /app/report.md
│   │   └── report.md             # Staged oracle report
│   └── tests/
│       ├── test.sh               # Runs evaluate.py
│       ├── evaluate.py           # Calls the grader library with a LiteLLM judge; writes reward.txt
│       ├── Dockerfile            # Verifier image: python:3.12-slim + litellm + rubric (grader library) + tests/
│       ├── task.json             # This task's query and weighted rubric
│       └── oracle_report-<task_id>.sha256  # Hash of solution/report.md, checked in ORACLE_MODE
```

Adapter code directory:

```
src/draco/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_draco.yaml
└── src/draco/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/
        │   └── Dockerfile
        ├── solution/
        │   └── solve.sh
        └── tests/
            ├── Dockerfile
            ├── test.sh
            └── evaluate.py
```

## Run Evaluation / Harness

Harbor Registry & Datasets makes running adapter evaluation easy and flexible. Every run except an `ORACLE_MODE=true` pipeline check calls the LLM judge in the verifier, so export the judge provider's key first (`OPENAI_API_KEY` for the default GPT-5.2 judge, or `GEMINI_API_KEY` with `JUDGE_MODEL=gemini/gemini-3-pro-preview`).

### Running with Datasets Registry

Simply run:

```bash
export OPENAI_API_KEY=...   # judge key (default judge: openai/gpt-5.2-2025-12-11)

# Oracle pipeline check (no judge calls; see Notes & Caveats)
ORACLE_MODE=true uvx --from harbor==0.27.0 harbor run -d perplexity-ai/draco

# Oracle graded by the real judge
uvx --from harbor==0.27.0 harbor run -d perplexity-ai/draco

# Use your specified agent and model
uvx --from harbor==0.27.0 harbor run -d perplexity-ai/draco -a <agent_name> -m "<model_name>"
```

from the adapters repository root to evaluate on the entire dataset.

However, if you choose to prepare the task directories locally and/or with custom versions/subsets for evaluation, you may either use `harbor run` or `harbor trial`. Instructions for using the adapter code to prepare task directories are provided in the [Usage](#usage-create-task-directories) section.

### Using Job Configurations

The example configuration file for the adapter is provided at `src/draco/run_draco.yaml`.

```bash
# From the repository root
# Run a job with the default adapter configuration
uvx --from harbor==0.27.0 harbor run -c src/draco/run_draco.yaml -a <agent_name> -m "<model_name>"

# Or run a job without configuration yaml but instead with locally prepared dataset path
uvx --from harbor==0.27.0 harbor run -p datasets/draco -a <agent_name> -m "<model_name>"

# Use the paper's primary Gemini-3-Pro judge configuration (thinking low, temperature 0.2)
JUDGE_MODEL=gemini/gemini-3-pro-preview JUDGE_REASONING_EFFORT=low JUDGE_TEMPERATURE=0.2 GEMINI_API_KEY=... \
  uvx --from harbor==0.27.0 harbor run -p datasets/draco -a <agent_name> -m "<model_name>"

# Resume a previously started job
uvx --from harbor==0.27.0 harbor job resume -p /path/to/jobs/directory
```

Results are saved in the `jobs/` directory by default (configurable via `jobs_dir` in the YAML config).

### Running Individual Trial

For quick testing or debugging a single task:

```bash
# Run a single task with oracle (pipeline check, no judge calls)
ORACLE_MODE=true uvx --from harbor==0.27.0 harbor trial start -p datasets/draco/<id>

# Run a single task with a specific agent and model
uvx --from harbor==0.27.0 harbor trial start -p datasets/draco/<id> -a <agent_name> -m "<model_name>"
```

Trial outputs are saved in the `trials/` directory by default (configurable via `--trials-dir`).

## Usage: Create Task Directories

```bash
cd src/draco
uv sync
uv run draco --output-dir ../../datasets/draco
```

Available flags:
- `--output-dir`: directory to write generated tasks to (defaults to `datasets/draco` at the repo root)
- `--limit`: generate only the first N tasks (sorted by `id`)
- `--overwrite`: overwrite existing tasks
- `--task-ids`: only generate these `id`s
- `--split`: `full` (default, all 100 tasks) or `parity` (the 10-task parity subset, see [Parity subset](#parity-subset))
- `--data-file`: use a local `test.jsonl` instead of downloading the pinned HF revision
- `--oracle-reports-dir`: stage `<id>.md` files from this directory as oracle reports (see Notes & Caveats)

Tasks are written to `datasets/draco/` with one directory per task. Each task follows the structure shown in ["Generated Task Structure"](#generated-task-structure) above.

## Comparison with Original Benchmark (Parity)

Formal parity ran on the 10-task seed-42 stratified subset (one task per domain) with 3 runs per side (60 formal trials). Both arms used Codex 0.118.0 with DeepSeek V4.1 Flash (`deepseek-v4-1-flash-261017`), identical container image, shared web search/fetch guard (80 requests / 45 min), 1 CPU / 2 GB RAM, and a 7,200s timeout. Both arms graded reports with the pinned `paper-instruments/rubric` (`eb0755a`) grader using the paper's GPT-5.2 judge configuration (`gpt-5.2-2025-12-11`, temperature `0`, reasoning effort `none`, `json_schema`). Original and Harbor 3-run ranges overlap (`62.50%-66.32%` vs `62.23%-63.72%`, per-task mean MSE `0.00233`, 0 agent timeouts, 0 judge errors). In Harbor round 3, task `9b35aaf1-f3cf-466f-96e5-dde018b0ef35` finished agent execution cleanly and saved `/app/report.md`, but its separate verifier image build timed out contacting `auth.docker.io`; the saved report was graded with the identical verifier image without rerunning the agent (`0.7091`), with both original failure logs and recovery artifacts preserved.

Links: [Adapter PR #63](https://github.com/harbor-framework/adapters/pull/63), [Dataset PR #365](https://github.com/harbor-framework/harbor-datasets/pull/365), [HF Parity Discussion #359](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/359), [Original-side parity runner fork](https://github.com/CatherineYin1213/rubric/tree/ef5d6bfaba84f25e51a4841f40b42737a51b4cfc/harbor_parity).

**Parity agent and environment note:** Parity did **not** use the plain registry task image (`python:3.12-slim + curl`) or stock `codex`. Both arms used the custom `draco-parity-codex:0.118.0` image (preinstalled Codex 0.118.0, custom `web` search/fetch CLI via `ddgs==9.16.1`, and `/app/AGENTS.md`), the custom `GuardedCodex` wrapper with an iptables egress firewall (only the host research guard and model relay TCP endpoints reachable, capped at 80 operations / 45 min), `research_policy.md` injected via Codex `developer_instructions`, a local Responses relay enforcing `max_output_tokens=32768`, and `model_auto_compact_token_limit=131072`. Registry runs with the default task image and stock agents are therefore not directly comparable to the parity scores below.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| Codex 0.118.0 | DeepSeek V4.1 Flash (`deepseek-v4-1-flash-261017`) | Normalized score (%) | 3 per side | 10 tasks (10%) | 64.42% ± 1.10% (64.44%, 62.50%, 66.32%) | 62.75% ± 0.49% (63.72%, 62.23%, 62.29%) |

### Parity subset

Parity runs on 10 of the 100 tasks, one per domain, so every domain is covered. Within each domain the adapter picks the task whose `sha256("42:<id>")` is smallest, so the subset depends only on the seed (42) and the pinned dataset revision. Generate it with:

```bash
uv run draco --split parity --output-dir ../../datasets/draco-parity
```

| Domain | Task id |
|--------|---------|
| Academic | `9b35aaf1-f3cf-466f-96e5-dde018b0ef35` |
| Finance | `72e81ce6-8d1f-4143-90d5-d25d7a212c85` |
| General Knowledge | `49d841f1-0c95-4a87-9b62-5e2a54e8e1a8` |
| Law | `928aea10-3918-484b-980e-19d13a747e30` |
| Medicine | `c2a1a24b-8a83-453f-9892-d17b533ffe93` |
| Needle in a Haystack | `6c59b2a0-c097-4c69-ad03-2c4ea2ec579b` |
| Personalized Assistant | `f004b46b-c0e7-4e86-a072-c7491328d538` |
| Shopping/Product Comparison | `4b089235-06e7-4f1f-a815-96bb146cbbde` |
| Technology | `8cf941c5-3ac1-4801-929b-8f5bab8691c7` |
| UX Design | `cd680e2e-c0b9-4b54-948c-fd824d804a52` |

Reproduction:

- **Both parity arms**: clone the published parity harness at [CatherineYin1213/rubric@ef5d6bfa/harbor_parity](https://github.com/CatherineYin1213/rubric/tree/ef5d6bfaba84f25e51a4841f40b42737a51b4cfc/harbor_parity) (either copy `harbor_parity/` to `src/draco/parity/` or export `DRACO_ADAPTER_SRC=/path/to/adapters/src/draco/src`). Build `draco-parity-codex:0.118.0` from `harbor_parity/Dockerfile`, start `draco-research-worker`, `research_guard.py`, `response_proxy.py`, and (for query-key gateways) `judge_proxy.py`, then run `harbor_parity/run.py prepare` (passing `--judge-base-url http://host.docker.internal:8773/v1` or an OpenAI `/v1` base URL) followed by `harbor_parity/run.py run --side original|harbor --round 1|2|3` and `harbor_parity/aggregate.py`. Full step-by-step commands are in `harbor_parity/README.md`.
- **Standard Harbor evaluation (plain registry image, not parity-equivalent)**:
  ```bash
  uvx --from harbor==0.27.0 harbor run -c src/draco/run_draco.yaml -a <agent> -m "<model>"
  ```
- **Metric**: the mean of per-task `reward` is the benchmark's average normalized score (0 to 1; the paper reports it as a percentage).

## Notes & Caveats

- **LLM judge required**: every verification calls the judge once per criterion (about 39 calls per task and 3,934 per full run), so judge cost scales with report length.
- **Judge model and settings**: the adapter defaults to the validated paper GPT-5.2 judge configuration (`openai/gpt-5.2-2025-12-11`, reasoning effort `none`, temperature `0`, `json_schema`; paper Table 15/16), which was used for both the 100-task judge-graded oracle check and the 3-run parity experiment. The paper's primary Gemini-3-Pro configuration (`gemini/gemini-3-pro-preview`, thinking level `low`, temperature `0.2`) remains supported by overriding `JUDGE_MODEL`, `JUDGE_TEMPERATURE`, and `JUDGE_REASONING_EFFORT`. The paper notes that absolute scores vary across judges (Table 15) while rankings stay stable, so parity must use the same judge and settings on both sides, and `judge_models_served` in `summary.json` should be checked to confirm which model actually graded.
- **Judge prompt version**: the grader library is installed from GitHub at commit `eb0755a` rather than from PyPI. The PyPI release (`rubric==2.2.0`) asks the judge for the verdict before the explanation; the paper's Appendix C.5 prompt, and the library from commit `fd34de1` onward, ask for the explanation first. Two small wording differences remain between the PDF and the library prompt ("strict about factual accuracy **and** flexible about wording" in the PDF versus "**but**" in the library, and one example criterion reading "base margin 17.2%" versus "base margin as 17.2%"); the library prompt is used unchanged.
- **Oracle**: DRACO ships no reference reports, so oracle validation has two parts:
  1. **Pipeline check, `ORACLE_MODE=true`** (same approach as the clbench adapter). The verifier confirms that `/app/report.md` is the staged oracle report (by SHA-256) and that the task's rubric loads, then writes reward 1.0 without calling the judge. Any other report fails the verifier without a reward, so a stray `ORACLE_MODE=true` cannot score an agent run. This is expected to give 100% on all 100 tasks at no judge cost. It validates the environment, solution and verifier wiring only, **not** grading correctness. Never set `ORACLE_MODE` for agent runs.
  2. **Grading check, real judge.** Run the oracle with `ORACLE_MODE` unset to grade the staged reports with the LLM judge. By default, `solution/report.md` is a rubric-derived report that restates each task's positive criteria under their axis. Pass `--oracle-reports-dir` to stage real reports instead, for example the best agent report per task from parity runs. Judge scores are not deterministic and are not expected to reach 1.0. Measured on all 100 tasks with the default rubric-derived reports (before the verifier moved to its own container; the grading code path is unchanged), judged by `gpt-5.2-2025-12-11` with the paper's GPT-5.2 settings (`JUDGE_REASONING_EFFORT=none`, `JUDGE_TEMPERATURE=0`; confirmed in `judge_models_served`): 3,934/3,934 criteria graded, mean reward 0.741 (median 0.789, range 0.054 to 0.980), mean pass rate 0.768. Four tasks first hit the judge endpoint's per-minute rate limit and were re-run at lower concurrency. The score is high because many DRACO criteria are phrased as statements ("States X"), so restating them reads as content; GPT-5.2 still marks a criterion UNMET when the report only lists it as a requirement.
- **Judge failures**: each judge call is retried up to `JUDGE_MAX_ATTEMPTS` times (default 5) with exponential backoff, and a response that is not bare JSON is parsed from the first `{...}` block. The library has no fallback for a criterion that cannot be graded, and dropping or zeroing one would change the score, so if any criterion still fails the verifier exits non-zero without writing a reward.
- **Reward range**: the reward is the clamped normalized score in [0, 1], as in the paper. The unclamped weighted sum is kept as `raw_score` in `summary.json`.
- **Empty reports**: a missing or empty `/app/report.md` scores 0.0 without calling the judge. Graded by the judge, it would have every positive criterion UNMET and the same clamped score of 0.
- **Agent prompt**: the paper's Appendix C.4 system prompt is specific to its Claude Opus baseline (server-side web search and code execution tools, and an "Exact Answer / Confidence" answer format); it is not part of the benchmark and is not used. Agents receive the query verbatim plus the output-location suffix.
- **Long reports**: each judge call carries the whole report without chunking. The default `openai/gpt-5.2-2025-12-11` judge has a 400k-token context window (larger than typical DRACO reports, though smaller than Gemini-3-Pro's 1M-token window); very long reports may exceed smaller-context judges and fail.
- **Time-sensitive queries**: rubrics reflect information available when the benchmark was built (late 2025), and web content changes over time, so scores can drift between runs on different dates.
- **Web access**: agents need internet access (`network_mode = "public"`) and a web search/fetch capability. The queries and rubrics are public on HuggingFace, so an agent searching the open web could in principle find the rubric for its task. The benchmark depends on open web research, so no network allowlist is applied.

## Installation / Prerequisites

Adapters are managed as standalone uv Python packages. You can add or remove dependencies using `uv add` / `uv remove` from the adapter directory:

```bash
cd src/draco
uv add <package>     # add a dependency
uv remove <package>  # remove a dependency
```

- Docker installed and running
- Harbor 0.27.0 or later (commands above use `uvx --from harbor==0.27.0`)
- Python 3.13+ with `uv` for task generation:
  ```bash
  cd src/draco
  uv sync
  ```
- API keys (export as environment variables):
  - Judge: `OPENAI_API_KEY` for the default judge (`openai/gpt-5.2-2025-12-11`), or the key for whichever provider `JUDGE_MODEL` points at (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`), or `JUDGE_API_KEY` + `JUDGE_API_BASE` for a LiteLLM proxy (plus `JUDGE_API_VERSION` and an `azure/<deployment>` model id for an Azure-style gateway)
  - Agent: model keys as needed by your agent

## Troubleshooting

- **`RewardFileNotFoundError` / verifier exit code 1**: at least one criterion could not be graded after all retries, usually a missing judge key, a bad `JUDGE_MODEL`, or a rate limit. Judge errors are in the verifier stdout.
- **`UnsupportedParamsError` for `temperature` or `reasoning_effort`**: the judge does not accept that setting. Export it as an empty string (e.g. `JUDGE_REASONING_EFFORT=`) to leave it unset.
- **`400 invalid argument` with structured output**: a Gemini gateway may reject the Chat-compatible schema while accepting the native Gemini API. Prefer `JUDGE_MODEL=gemini/<model>` with `JUDGE_API_BASE` set to its native prefix (commonly `/v1beta`), retaining `JUDGE_RESPONSE_FORMAT=json_schema`. If a gateway only supports text, explicitly set `JUDGE_RESPONSE_FORMAT=text` on both parity arms: this omits the API schema parameter but retains the original JSON prompt and local `PerCriterionOutput` validation. Validate real reports, since a small fixture does not establish reliable JSON output. There is no automatic fallback or change to prompts, weights or scoring.
- **Judge rate limits**: lower `JUDGE_MAX_CONCURRENT` (default 20) or `n_concurrent_trials`.
- **Verifier timeout**: reports with many criteria can take minutes. `[verifier].timeout_sec` is 1800.
- **HF download fails behind a corporate proxy**: download `test.jsonl` manually and pass `--data-file`.

## Citation

```bibtex
@misc{draco2026,
  title={DRACO: A Cross-Domain Benchmark for Deep Research Accuracy, Completeness, and Objectivity},
  author={Joey Zhong and Hao Zhang and Clare Southern and Jeremy Yang and Thomas Wang and Kate Jung and Shu Zhang and Denis Yarats and Johnny Ho and Jerry Ma},
  year={2026},
  url={https://arxiv.org/abs/2602.11685}
}
```

## Authors & Contributions
This adapter is developed and maintained by [Jianing Yin](mailto:jianingyin@alumni.upenn.edu).

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines

## Acknowledgement

Thanks to the DRACO authors (Perplexity AI) and the Harbor maintainers.
