## ResearchRubrics → Harbor Adapter

## Overview

This adapter converts **ResearchRubrics** ([Sharma et al., 2025](https://arxiv.org/abs/2511.07685), ICLR 2026) from Scale AI into Harbor task format. ResearchRubrics evaluates deep research (DR) agents on open-ended research requests, grading each long-form report against expert-written, weighted rubric criteria with an LLM judge.

- **Source**: [ScaleAI/researchrubrics](https://huggingface.co/datasets/ScaleAI/researchrubrics) on HuggingFace (MIT), revision `85de3115`; grading code at [scaleapi/researchrubrics](https://github.com/scaleapi/researchrubrics) (MIT), commit `2dc80e2`.
- **Split**: a single split of 101 prompts with 2,593 rubric criteria (20–43 per prompt).
- **Domains**: AI & ML (17), Historical Analysis (13), Business Planning & Research (12), Technical Documentation (12), General Consumer Research (11), Hypotheticals & Philosophy (11), STEM (8), Creative Writing (6), Other (6), Current Events (5).
- **Task type**: open-ended web research producing a Markdown report, graded by LLM-as-a-judge.
- **This adapter produces 101 tasks**, one per upstream `sample_id`, with no exclusions.
- **Main adaptation**: the upstream prompt is passed through verbatim, with a short suffix telling the agent to write its report to `/app/report.md`. Upstream grades reports that DR systems produced outside any harness, so it defines no agent prompt of its own.

## What is ResearchRubrics?

ResearchRubrics is a benchmark for deep research agents, built with 2,800+ hours of expert annotation. Each prompt comes with fine-grained rubric criteria grouped into six axes: Explicit Criteria, Implicit Criteria, Synthesis of Information, References & Citation Quality, Communication Quality, and Instruction Following. Each criterion has a weight from −5 to +5 (plus one +10 and one 0 in the released data). Negative weights penalize undesirable content such as hallucinations or off-topic material. Prompts are also tagged along three complexity axes: conceptual breadth, logical nesting, and exploration.

The original metric is the **rubric compliance score**. An LLM judge (Gemini 2.5 Pro in the released code) grades each criterion as Satisfied (1.0) or Not Satisfied (0.0). The score is

```
compliance = Σ (weight_i × score_i) / Σ (positive weights)
```

Negative-weight criteria appear only in the numerator, so a satisfied negative criterion lowers the score. The benchmark score is the mean compliance across prompts. The paper reports that leading DR systems (Gemini Deep Research, OpenAI Deep Research) reach under 68% average compliance.

## Adapter Features

- Loads the dataset from a pinned HuggingFace revision (or a local `--data-file`), so tasks and task names are reproducible.
- Stable task IDs: each task directory and name uses the upstream `sample_id` (`scaleai/researchrubrics__<sample_id>`).
- Complexity and domain tags (`domain`, `conceptual_breadth`, `logical_nesting`, `exploration`, `n_rubrics`) are stored in `task.toml` `[metadata]` for slicing results.
- The verifier is a faithful port of the upstream evaluator:
  - the four upstream prompt templates are copied verbatim into `tests/prompts/`
  - one judge call per rubric, binary grading, JSON response format, `max_tokens=50000`, three attempts with exponential backoff, 20 concurrent calls
  - reports over 150k estimated tokens use the upstream chunk + synthesis path
  - a judge response that still cannot be parsed after retries scores 0.0, as upstream; a judge outage fails the verifier instead (see Notes & Caveats)
- Any LiteLLM-supported judge can be used via `JUDGE_MODEL` (default `gemini/gemini-2.5-pro`), with optional `JUDGE_API_BASE` / `JUDGE_API_KEY` for proxies and `JUDGE_API_VERSION` for Azure-style gateways (`JUDGE_MODEL=azure/<deployment>`).
- Per-rubric verdicts, judge reasoning and a summary are written to `/logs/verifier/rubric_results.jsonl` and `/logs/verifier/summary.json`. Both record the model name the endpoint reported for each judgement (`judge_model_served` / `judge_models_served`), since a gateway may route a requested name to a different model.
- The verifier runs in its own container (`environment_mode = "separate"`), built from `tests/Dockerfile`. Only `/app/report.md` is copied over from the agent's container, so the agent never sees the rubrics, the judge prompts or the judge client and cannot tamper with them. A symlinked or non-UTF-8 report counts as missing.

## Generated Task Structure

```
researchrubrics/
├── {sample_id}/
│   ├── task.toml                 # Task config; report handoff (artifacts); separate verifier; judge env in [verifier.env]
│   ├── instruction.md            # Upstream prompt + output location (/app/report.md)
│   ├── environment/
│   │   └── Dockerfile            # Agent image: python:3.12-slim + curl
│   ├── solution/
│   │   ├── solve.sh              # Copies report.md to /app/report.md
│   │   └── report.md             # Staged oracle report
│   └── tests/
│       ├── Dockerfile            # Verifier image: python:3.12-slim + litellm (judge client) + tests/
│       ├── test.sh               # Runs evaluate.py
│       ├── evaluate.py           # Upstream rubric evaluator port; writes reward.txt
│       ├── rubrics.json          # This task's weighted rubric criteria
│       ├── oracle_report.sha256  # Hash of solution/report.md, checked in ORACLE_MODE
│       └── prompts/              # Upstream judge prompts (verbatim)
```

Adapter code directory:

```
src/researchrubrics/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_researchrubrics.yaml
└── src/researchrubrics/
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
            ├── evaluate.py
            └── prompts/
```

## Run Evaluation / Harness

Harbor Registry & Datasets makes running adapter evaluation easy and flexible. Every run except an `ORACLE_MODE=true` pipeline check calls the LLM judge in the verifier, so export the judge provider's key first (`GEMINI_API_KEY` for the default judge).

### Running with Datasets Registry

Simply run:

```bash
export GEMINI_API_KEY=...   # judge key (default judge: gemini/gemini-2.5-pro)

# Oracle pipeline check (no judge calls; see Notes & Caveats)
ORACLE_MODE=true uvx --from harbor==0.25.0 harbor run -d scaleai/researchrubrics

# Oracle graded by the real judge
uvx --from harbor==0.25.0 harbor run -d scaleai/researchrubrics

# Use your specified agent and model
uvx --from harbor==0.25.0 harbor run -d scaleai/researchrubrics -a <agent_name> -m "<model_name>"
```

from the adapters repository root to evaluate on the entire dataset.

However, if you choose to prepare the task directories locally and/or with custom versions/subsets for evaluation, you may either use `harbor run` or `harbor trial`. Instructions for using the adapter code to prepare task directories are provided in the [Usage](#usage-create-task-directories) section.

### Using Job Configurations

The example configuration file for the adapter is provided at `src/researchrubrics/run_researchrubrics.yaml`.

```bash
# From the repository root
# Run a job with the default adapter configuration
uvx --from harbor==0.25.0 harbor run -c src/researchrubrics/run_researchrubrics.yaml -a <agent_name> -m "<model_name>"

# Or run a job without configuration yaml but instead with locally prepared dataset path
uvx --from harbor==0.25.0 harbor run -p datasets/researchrubrics -a <agent_name> -m "<model_name>"

# Use a different judge (any LiteLLM model id)
JUDGE_MODEL=openai/gpt-4.1 JUDGE_MAX_TOKENS=32768 OPENAI_API_KEY=... \
  uvx --from harbor==0.25.0 harbor run -p datasets/researchrubrics -a <agent_name> -m "<model_name>"

# Resume a previously started job
uvx --from harbor==0.25.0 harbor job resume -p /path/to/jobs/directory
```

Results are saved in the `jobs/` directory by default (configurable via `jobs_dir` in the YAML config).

### Running Individual Trial

For quick testing or debugging a single task:

```bash
# Run a single task with oracle (pipeline check, no judge calls)
ORACLE_MODE=true uvx --from harbor==0.25.0 harbor trial start -p datasets/researchrubrics/<sample_id>

# Run a single task with a specific agent and model
uvx --from harbor==0.25.0 harbor trial start -p datasets/researchrubrics/<sample_id> -a <agent_name> -m "<model_name>"
```

Trial outputs are saved in the `trials/` directory by default (configurable via `--trials-dir`).

## Usage: Create Task Directories

```bash
cd src/researchrubrics
uv sync
uv run researchrubrics --output-dir ../../datasets/researchrubrics
```

Available flags:
- `--output-dir`: directory to write generated tasks to (defaults to `datasets/researchrubrics` at the repo root)
- `--limit`: generate only the first N tasks (sorted by `sample_id`)
- `--overwrite`: overwrite existing tasks
- `--task-ids`: only generate these `sample_id`s
- `--split`: `full` (default, all 101 tasks) or `parity` (the 10-task parity subset, see [Parity subset](#parity-subset))
- `--data-file`: use a local `processed_data.jsonl` instead of downloading the pinned HF revision
- `--oracle-reports-dir`: stage `<sample_id>.md` files from this directory as oracle reports (see Notes & Caveats)

Tasks are written to `datasets/researchrubrics/` with one directory per task. Each task follows the structure shown in ["Generated Task Structure"](#generated-task-structure) above.

## Comparison with Original Benchmark (Parity)

Formal parity ran on the 10-task seed-42 stratified subset (one task per domain) with 3 runs per side (60 formal trials). Both arms used Codex 0.118.0 with DeepSeek V4.1 Flash (`deepseek-v4-1-flash-261017`), identical container image, shared web search/fetch guard (80 requests / 45 min), 1 CPU / 2 GB RAM, and a 7,200s timeout. Both arms graded reports with the upstream default judge Gemini 2.5 Pro (`gemini-2.5-pro`, `max_tokens=50000`, `json_object`, verbatim upstream prompts). Original and Harbor 3-run ranges overlap (`72.70%-74.25%` vs `70.49%-74.51%`, per-task mean MSE `0.00179`, 0 agent timeouts, 0 judge errors).

Links: [Adapter PR #5](https://github.com/harbor-framework/adapters/pull/5), [Dataset PR #366](https://github.com/harbor-framework/harbor-datasets/pull/366), [HF Parity Discussion #362](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/362), [Original-side parity runner fork](https://github.com/CatherineYin1213/researchrubrics/tree/89531f584e4704b426da18c9f0854ce74e630ed6/harbor_parity).

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| Codex 0.118.0 | DeepSeek V4.1 Flash (`deepseek-v4-1-flash-261017`) | Rubric compliance score (%) | 3 per side | 10 tasks (9.9%) | 73.36% ± 0.46% (74.25%, 73.13%, 72.70%) | 72.49% ± 1.16% (74.51%, 70.49%, 72.48%) |

### Parity subset

Parity runs on 10 of the 101 tasks, one per domain, so every domain is covered. Within each domain the adapter picks the task whose `sha256("42:<sample_id>")` is smallest, so the subset depends only on the seed (42) and the pinned dataset revision. Generate it with:

```bash
uv run researchrubrics --split parity --output-dir ../../datasets/researchrubrics-parity
```

| Domain | Task id |
|--------|---------|
| AI & ML | `6847465956a0f6376a605355` |
| Business Planning & Research | `684397d188c1deceb49af31c` |
| Creative Writing | `6847465956a0f6376a60542d` |
| Current Events | `6847465956a0f6376a605441` |
| General Consumer Research | `683a58c9a7e7fe4e76958492` |
| Historical Analysis | `6847465956a0f6376a6053b5` |
| Hypotheticals & Philosophy | `6847465956a0f6376a605469` |
| Other | `6847465956a0f6376a6054a7` |
| STEM | `683a58c9a7e7fe4e7695849b` |
| Technical Documentation | `6847465956a0f6376a60542a` |

Reproduction:

- **Original side**: `parity/run.py --side original` generates reports by running
  the pinned Codex CLI directly in Docker; `parity/upstream_grade.py` grades them
  with the unmodified [upstream evaluator](https://github.com/scaleapi/researchrubrics)
  at commit `2dc80e2d4c38ddd80439517c259d93c6954b193f`.
- **Harbor side**: `parity/run.py --side harbor` invokes Harbor's installed Codex
  agent and this adapter's separate verifier, with the same agent image,
  instructions, model, judge and limits. See the full commands in the parity README.
- **Search tools**: both arms receive the same `web search` (Bing via ddgs 9.16.1)
  and HTML/PDF `web fetch` commands. The model gateway's native search was denied
  during preflight, so it is disabled on both sides. This is a parity harness
  configuration, not a claim to reproduce the proprietary systems in the paper.
- **Metric**: the mean of per-task `reward` is the benchmark's average compliance score. Rewards can be negative for reports that satisfy many negative-weight criteria.

## Notes & Caveats

- **LLM judge required**: every verification calls the judge once per rubric (about 26 calls per task and 2,593 per full run), so judge cost scales with report length. The released code estimates $0.01–$0.05 per call with Gemini 2.5 Pro.
- **Judge model**: upstream hardcodes the dated preview `gemini-2.5-pro-preview-06-05` behind a LiteLLM proxy (`litellm_proxy/...`). The adapter defaults to `gemini/gemini-2.5-pro`, the GA release of the same model, called directly. As of October 2026 Google no longer serves the 2.5 models to new API users (existing users keep access), so new accounts may need a different judge or a gateway that still serves 2.5 Pro. Any LiteLLM id works via `JUDGE_MODEL`. Parity must use the same judge on both sides, and `judge_models_served` in `summary.json` should be checked to confirm which model actually graded.
- **Oracle**: ResearchRubrics ships no reference reports, so oracle validation has two parts:
  1. **Pipeline check, `ORACLE_MODE=true`** (same approach as the clbench adapter). The verifier confirms that `/app/report.md` is the staged oracle report (by SHA-256) and that the task's rubrics load, then writes reward 1.0 without calling the judge. Any other report fails the verifier without a reward, so a stray `ORACLE_MODE=true` cannot score an agent run. This is expected to give 100% on all 101 tasks at no judge cost. It validates the environment, solution and verifier wiring only, **not** grading correctness. Never set `ORACLE_MODE` for agent runs.
  2. **Grading check, real judge.** Run the oracle with `ORACLE_MODE` unset to grade the staged reports with the LLM judge. By default, `solution/report.md` is a rubric-derived report that restates each task's positive criteria. Pass `--oracle-reports-dir` to stage real reports instead, for example the best agent report per task from parity runs. Judge scores are not deterministic and are not expected to reach 1.0. Measured on all 101 tasks with the default rubric-derived reports (before the verifier moved to its own container; the grading code path is unchanged), judged by `gemini-2.5-pro` (as reported in `judge_models_served`): 2,593/2,593 rubrics graded, 0 judge errors, 0 trial exceptions, mean reward 0.210 (median 0.132, range −0.125 to 0.750, 6 tasks below 0). The low score is expected: these reports restate the criteria instead of doing the research, and the judge marks most content criteria as not met.
- **Negative rewards**: the reward is the upstream compliance score, unclamped. A report that satisfies more negative-weight criteria than positive ones scores below 0.
- **JSON mode through Azure-style gateways**: LiteLLM drops `response_format` for Azure deployments it does not recognize (e.g. a Gemini model behind an Azure-style gateway), and the judge then wraps its JSON in a Markdown fence that upstream's `json.loads` rejects. The verifier passes `allowed_openai_params=["response_format"]` so the setting is always sent. Parsing is unchanged from upstream.
- **Judge failures**: each rubric gets three attempts, as upstream. If the judge answers but its response still cannot be parsed, the rubric scores 0.0 with verdict `Error`, as upstream. Upstream also scores 0.0 when the judge call itself fails (connection error, timeout, rate limit, bad key); the adapter treats that as an outage instead: if any rubric gets no judge response, or no response for the task can be parsed at all, the verifier exits non-zero without writing a reward, so an outage or a configuration error never shows up as a score.
- **Empty reports**: a missing or empty `/app/report.md` scores 0.0. Upstream skips reports it cannot load, which has the same effect on the mean.
- **Context limit**: chunking triggers above 150k estimated tokens (600k characters), as in upstream, which assumes Gemini 2.5 Pro's context window. With a smaller-context judge, a very long report can exceed the judge's context; that call then fails and the verifier exits without a reward. Set `JUDGE_MAX_TOKENS` below the judge's output limit for non-Gemini judges.
- **Time-sensitive prompts**: some prompts (e.g. Current Events) refer to dated events, and web content changes over time, so scores can drift between runs on different dates.
- **Web access**: agents need internet access (`network_mode = "public"`) and a web search/fetch capability. The prompts and rubrics are public on HuggingFace, so an agent searching the open web could in principle find the rubric for its task. The benchmark depends on open web research, so no network allowlist is applied, as upstream.

## Installation / Prerequisites

Adapters are managed as standalone uv Python packages. You can add or remove dependencies using `uv add` / `uv remove` from the adapter directory:

```bash
cd src/researchrubrics
uv add <package>     # add a dependency
uv remove <package>  # remove a dependency
```

- Docker installed and running
- Harbor 0.25.0 or later (commands above use `uvx --from harbor==0.25.0`)
- Python 3.13+ with `uv` for task generation:
  ```bash
  cd src/researchrubrics
  uv sync
  ```
- API keys (export as environment variables):
  - Judge: `GEMINI_API_KEY` for the default judge, or the key for whichever provider `JUDGE_MODEL` points at (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`), or `JUDGE_API_KEY` + `JUDGE_API_BASE` for a LiteLLM proxy (plus `JUDGE_API_VERSION` and an `azure/<deployment>` model id for an Azure-style gateway)
  - Agent: model keys as needed by your agent

## Troubleshooting

- **`RewardFileNotFoundError` / verifier exit code 1**: a judge call failed after three attempts (missing key, bad model id, outage, rate limit), or no judge response for the task could be parsed. Check that the judge key is exported on the host and that `JUDGE_MODEL` is a valid LiteLLM model id. Judge errors are in the verifier output, and per-rubric results in `/logs/verifier/rubric_results.jsonl`.
- **Judge rejects `max_tokens`**: non-Gemini judges often allow fewer than 50,000 output tokens. Set `JUDGE_MAX_TOKENS` (e.g. `32768`).
- **Judge rate limits**: lower `JUDGE_MAX_CONCURRENT` (default 20) or `n_concurrent_trials`.
- **Verifier timeout**: long reports with many rubrics can take minutes. `[verifier].timeout_sec` is 1800.
- **HF download fails behind a corporate proxy**: download `processed_data.jsonl` manually and pass `--data-file`.

## Citation

```bibtex
@misc{sharma2025researchrubricsbenchmarkpromptsrubrics,
  title={ResearchRubrics: A Benchmark of Prompts and Rubrics For Evaluating Deep Research Agents},
  author={Manasi Sharma and Chen Bo Calvin Zhang and Chaithanya Bandi and Clinton Wang and Ankit Aich and Huy Nghiem and Tahseen Rabbani and Ye Htet and Brian Jang and Sumana Basu and Aishwarya Balwani and Denis Peskoff and Marcos Ayestaran and Sean M. Hendryx and Brad Kenstler and Bing Liu},
  year={2025},
  eprint={2511.07685},
  archivePrefix={arXiv},
  primaryClass={cs.AI},
  url={https://arxiv.org/abs/2511.07685}
}
```

## Authors & Contributions
This adapter is developed and maintained by [Jianing Yin](mailto:jianingyin@alumni.upenn.edu).

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines

## Acknowledgement

Thanks to the ResearchRubrics authors (Scale AI) and the Harbor maintainers.
