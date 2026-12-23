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
│       ├── oracle_report-<sample_id>.sha256  # Hash of solution/report.md, checked in ORACLE_MODE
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
ORACLE_MODE=true uvx --from harbor==0.27.0 harbor run -d scaleai/researchrubrics

# Oracle graded by the real judge
uvx --from harbor==0.27.0 harbor run -d scaleai/researchrubrics

# Use your specified agent and model
uvx --from harbor==0.27.0 harbor run -d scaleai/researchrubrics -a <agent_name> -m "<model_name>"
```

from the adapters repository root to evaluate on the entire dataset.

However, if you choose to prepare the task directories locally and/or with custom versions/subsets for evaluation, you may either use `harbor run` or `harbor trial`. Instructions for using the adapter code to prepare task directories are provided in the [Usage](#usage-create-task-directories) section.

### Using Job Configurations

The example configuration file for the adapter is provided at `src/researchrubrics/run_researchrubrics.yaml`.

```bash
# From the repository root
# Run a job with the default adapter configuration
uvx --from harbor==0.27.0 harbor run -c src/researchrubrics/run_researchrubrics.yaml -a <agent_name> -m "<model_name>"

# Or run a job without configuration yaml but instead with locally prepared dataset path
uvx --from harbor==0.27.0 harbor run -p datasets/researchrubrics -a <agent_name> -m "<model_name>"

# Use a different judge (any LiteLLM model id; JUDGE_MAX_TOKENS is forwarded via [verifier.env])
JUDGE_MODEL=openai/gpt-4.1 JUDGE_MAX_TOKENS=32768 OPENAI_API_KEY=... \
  uvx --from harbor==0.27.0 harbor run -p datasets/researchrubrics -a <agent_name> -m "<model_name>"

# Resume a previously started job
uvx --from harbor==0.27.0 harbor job resume -p /path/to/jobs/directory
```

Results are saved in the `jobs/` directory by default (configurable via `jobs_dir` in the YAML config).

### Running Individual Trial

For quick testing or debugging a single task:

```bash
# Run a single task with oracle (pipeline check, no judge calls)
ORACLE_MODE=true uvx --from harbor==0.27.0 harbor trial start -p datasets/researchrubrics/<sample_id>

# Run a single task with a specific agent and model
uvx --from harbor==0.27.0 harbor trial start -p datasets/researchrubrics/<sample_id> -a <agent_name> -m "<model_name>"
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

Formal parity ran on the 10-task seed-42 stratified subset (one task per domain) with 3 runs per side (60 formal trials) on Harbor 0.27.0 (`cf4bd004`). Original and Harbor 3-run ranges overlap (`72.70%-74.25%` vs `70.49%-74.51%`, per-task mean MSE `0.00179`, 0 agent timeouts, 0 unscored trials).

Links: [Adapter PR #5](https://github.com/harbor-framework/adapters/pull/5), [Dataset PR #366](https://github.com/harbor-framework/harbor-datasets/pull/366), [HF Parity Discussion #362](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/362), [Original-side parity runner fork](https://github.com/CatherineYin1213/researchrubrics/tree/494a3bec042347ce8129ff7748e97837519bd127/harbor_parity).

**Parity agent, environment, sanity stage, and judge route note:** Parity did **not** use the plain registry task image (`python:3.12-slim + curl`) or stock `codex`. Both arms used a custom parity image built from `harbor_parity/guarded-agent/Dockerfile` (preinstalled Codex 0.118.0, custom `web` search/fetch CLI via `ddgs==9.16.1` whose Bing backend falls back to automatic providers, and `/app/AGENTS.md`), the custom `GuardedCodex` wrapper with an iptables egress firewall (80 operations / 45 min), `research_policy.md` injected via Codex `developer_instructions`, a local Responses relay enforcing `max_output_tokens=32768`, and `model_auto_compact_token_limit=131072`. The `sanity` pre-check in `guarded_run.py` ran 1 task (`ids[:1]`, 22 rubrics per side = 44 rubric judgments), followed by 3 formal rounds of all 10 tasks per side (252 rubrics x 6 = 1,512 rubric judgments; 1,556 distinct rubric judgments total). On the judge side, both arms sent `max_tokens=50000`, `json_object`, and verbatim upstream prompts through the local judge relay, which forwarded requests under gateway alias `gemini-3-pro-preview`; the gateway reported `served_model = "gemini-2.5-pro"` on all 1,558 successful calls (backend weights are not independently verified, and the route was identical on both arms). During the published Dec 13 runs, the relay did not retry 429s itself: the 611 HTTP 429 rows in `judge-transport.jsonl` (0.34 to 2.70 s each) were retried by LiteLLM's OpenAI SDK client inside the evaluator's 3 attempts (proxy-side 429 backoff in `judge_proxy.py` was added later in commit `89531f5`). Registry runs with the default image and stock agents are not directly comparable to these parity numbers.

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

- **Both parity arms**: clone the published parity harness at [CatherineYin1213/researchrubrics@494a3bec/harbor_parity](https://github.com/CatherineYin1213/researchrubrics/tree/494a3bec042347ce8129ff7748e97837519bd127/harbor_parity), run commands from the fork root, and export `RR_ADAPTER_SRC=/path/to/adapters/src/researchrubrics/src`. Build the guarded agent image (`docker build -t rr-parity-codex:0.118.0 harbor_parity/guarded-agent`) and start the separate research worker container (`docker run -d --name rr-research-worker --network bridge rr-parity-codex:0.118.0 sleep infinity`), then start `harbor_parity/research_guard.py --worker rr-research-worker`, `harbor_parity/response_proxy.py`, and `harbor_parity/judge_proxy.py` (with `--model-map` if your gateway requires an alias; note `judge_proxy.py` adds proxy-side 429 backoff committed after the Dec 13 runs in `89531f5`), then run:
  1. `uv run --script harbor_parity/guarded_run.py --workspace /path/to/exp prepare --image <image> --base-url <url> --agent-base-url http://host.docker.internal:8871/v1 --research-guard-url http://host.docker.internal:8872 --judge-base-url http://host.docker.internal:8873/v1`
  2. `uv run --script harbor_parity/guarded_run.py --workspace /path/to/exp run --side original|harbor --round sanity|1|2|3 --env-file /path/to/.env --agent-api-key-env <agent_key> --judge-api-key-env <judge_key> --upstream-dir /path/to/scaleapi/researchrubrics --harbor /path/to/harbor`
  3. `python harbor_parity/guarded_aggregate.py --workspace /path/to/exp --rounds 1 2 3`
- **Search tools**: both arms receive the same `web search` (`ddgs==9.16.1`, which disables Bing and falls back to automatic search providers) and HTML/PDF `web fetch` commands. Native web search is disabled on both sides.
- **Metric**: the mean of per-task `reward` is the benchmark's average compliance score. Rewards can be negative for reports that satisfy many negative-weight criteria.

## Notes & Caveats

- **LLM judge required**: every verification calls the judge once per rubric (about 26 calls per task and 2,593 per full run), so judge cost scales with report length. The released code estimates $0.01–$0.05 per call with Gemini 2.5 Pro.
- **Judge model and served-model check**: upstream hardcodes the dated preview `gemini-2.5-pro-preview-06-05` behind a LiteLLM proxy (`litellm_proxy/...`). The adapter defaults to `gemini/gemini-2.5-pro`. Note that since December 1, 2026 Google's Gemini API routes `gemini-2.5-pro` to `gemini-3.8-flash` (see Google's Gemini API deprecation docs), so users requiring strict historical weights should point `JUDGE_MODEL` / `JUDGE_API_BASE` at a pinned gateway or choose another LiteLLM model (and set `JUDGE_MAX_TOKENS` if its output limit is below 50,000). Also note that for `gemini/` models, LiteLLM 1.77.7 echoes the requested model name into `response.model`, so `judge_models_served` in `summary.json` only reflects backend routing on OpenAI-compatible gateways that return a distinct served model ID.
- **Oracle**: ResearchRubrics ships no reference reports, so oracle validation has two parts:
  1. **Pipeline check, `ORACLE_MODE=true`** (same approach as the clbench adapter). The verifier confirms that `/app/report.md` is the staged oracle report (by SHA-256) and that the task's rubrics load, then writes reward 1.0 without calling the judge. Any other report fails the verifier without a reward, so a stray `ORACLE_MODE=true` cannot score an agent run. This is expected to give 100% on all 101 tasks at no judge cost. It validates the environment, solution and verifier wiring only, **not** grading correctness. Never set `ORACLE_MODE` for agent runs.
  2. **Grading check, real judge.** Run the oracle with `ORACLE_MODE` unset to grade the staged reports with the LLM judge. By default, `solution/report.md` is a rubric-derived report that restates each task's positive criteria. Pass `--oracle-reports-dir` to stage real reports instead, for example the best agent report per task from parity runs. Judge scores are not deterministic and are not expected to reach 1.0. Measured on all 101 tasks with the default rubric-derived reports (before the verifier moved to its own container and before `_parse_judge_payload` validation was added in `d707789`), judged by `gemini-2.5-pro` (as reported in `judge_models_served`): 2,593/2,593 rubrics graded, 0 judge errors, 0 trial exceptions, mean reward 0.210 (median 0.132, range −0.125 to 0.750, 6 tasks below 0). The low score is expected: these reports restate the criteria instead of doing the research, and the judge marks most content criteria as not met.
- **Negative rewards**: the reward is the upstream compliance score, unclamped. A report that satisfies more negative-weight criteria than positive ones scores below 0.
- **Deviations from upstream grading and error handling**:
  1. **Binary score and verdict validation**: unlike upstream's bare `float(data.get("score"))`, `_parse_judge_payload()` rejects non-finite or non-binary scores (only `0.0` and `1.0` are accepted, booleans excluded), rejects any `verdict` other than exact `satisfied` or `not satisfied` (case-insensitive after `.strip()`, so e.g. `"Satisfied."` with trailing punctuation is rejected here whereas upstream accepts it), and rejects `verdict`/`score` contradictions (`Satisfied` = `1.0`, `Not Satisfied` = `0.0`), retrying up to 3 times and falling back to `verdict="Error"` / `score=0.0` rather than propagating invalid values into `reward.txt`.
  2. **Judge outages and retries**: upstream scores `0.0` when the judge call itself raises (connection error, timeout, rate limit, auth). Here `tests/Dockerfile` installs `tenacity` and `_complete()` passes `num_retries=2` to `litellm.acompletion` for `gemini/` models (matching the 2 SDK retries LiteLLM's `openai/` client already applies), giving both routes up to 9 attempts inside the 3-attempt loop under transient 429s; any exhausted judge outage exits non-zero without writing `reward.txt`. Always inspect trial exceptions and resume errored trials before reading a job mean (Harbor 0.26.0+ excludes trials without rewards from the job mean, whereas Harbor 0.25.0 counted them as 0).
  3. **Missing, symlinked, or non-UTF-8 reports**: upstream scores an empty report `0.0` and keeps it in the average, while dropping missing or non-UTF-8 files. Here a missing, symlinked, or non-UTF-8 `/app/report.md` also scores `0.0` rather than being dropped from the denominator.
  4. **All rubrics unparseable**: if every rubric for a task fails to parse (`evaluated == 0`), the adapter exits non-zero without writing `reward.txt` (`evaluate.py`), whereas upstream writes `0.0`.
- **JSON mode through Azure-style gateways**: LiteLLM drops `response_format` for Azure deployments it does not recognize (e.g. a Gemini model behind an Azure-style gateway), and the judge then wraps its JSON in a Markdown fence that `json.loads` rejects. The verifier passes `allowed_openai_params=["response_format"]` so the setting is always sent.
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
- Harbor 0.27.0 or later (commands above use `uvx --from harbor==0.27.0`)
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
