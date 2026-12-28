# τ-Rec → Harbor Adapter

## Overview

This adapter brings [τ-Rec](https://github.com/nbharaths/tau-rec) to Harbor. τ-Rec is a verifiable benchmark for agentic conversational recommender systems. In each task an agent talks to a simulated user, uses catalog tools, follows a written policy, and makes a movie recommendation, or abstains if nothing in the catalog fits.

- **Size:** 60 tasks, every task in τ-Rec's `movies-v1` track (the `data` track) at v2.1.0. 55 have at least one valid movie; 5 are `no_valid_recommendation` tasks where the correct move is to abstain. Catalog: 153 movies. Language: English.
- **Not included:** the books track (`books-wikidata-v2`), which is a separate track.
- **Provenance:** [github.com/nbharaths/tau-rec](https://github.com/nbharaths/tau-rec), tag `v2.1.0` (commit `8b4c3e6823add74f6c209fff864e2eae6849880c`). MIT license.
- **Main change for Harbor:** τ-Rec's own orchestrator, tools, user simulator and scorer run unchanged in a sidecar container (`movie-runtime`), which exposes the conversation and catalog tools to the agent over MCP. The agent's container holds no τ-Rec code or data.

## What is τ-Rec?

Most conversational recommender benchmarks use an LLM as the judge, which can be biased and inconsistent. τ-Rec checks success programmatically instead. Each task states the user's constraints as structured predicates over the catalog (`runtime <= 120`, `genres contains Comedy`, ...). The simulated user reveals them at a controlled rate: some up front, some only when asked, and some never, so the agent has to infer them from rejections. A trial's reward is `constraint × policy`: 1 only if the final recommendation satisfies every constraint (or, on `no_valid_recommendation` tasks, the agent correctly abstains) and the agent broke no policy rule. τ-Rec reports `pass^k` over repeated trials to reward consistency. Paper: *τ-Rec: A Verifiable Benchmark for Agentic Recommender Systems*, RecSys 2026 ([doi:10.1145/3773078.3831847](https://doi.org/10.1145/3773078.3831847)).

## Adapter Features

- **Native runtime in a sidecar.** The `movie-runtime` sidecar runs τ-Rec's own `Orchestrator`, `ToolKit`, user simulator and policy. The agent reaches it only through MCP tools (start the conversation, message the user, search and inspect the catalog, recommend). Nothing is re-implemented, so the conversation and scoring are τ-Rec's.
- **Tamper-resistant grading.** The authoritative conversation trace is written to a sidecar-only path (`/var/lib/tau-rec/trace.json`) and collected by Harbor as an artifact after the agent stops. Grading runs in a separate verifier environment (`environment_mode = "separate"`) built from a pinned τ-Rec clone, using τ-Rec's `CombinedEvaluator`. A forged trace written from the agent's container does not change the reward (tested).
- **Failed runs are not scores.** Natively, a trial whose user simulator, tools or orchestrator raises is logged as FAIL and left unscored. Here the sidecar marks such a trace (`trial_error`) and the verifier exits non-zero, so Harbor records a verifier error (`RewardFileNotFoundError`) instead of a reward of 0. An agent cannot use this to void a trial it is losing. An error it reports itself scores as its trace does. A turn that would make the runtime raise (malformed tool calls, an argument of the wrong type for the tool's schema, a message over 10,000 bytes) is refused with a tool error before it reaches the runtime, and the trial goes on. Checked in Harbor trials with a failing simulator, and with an agent that tries each refused turn and then loses (reward 0.0).
- **Answers out of reach.** The agent's image is Python plus `mcp` only, the tools it sees are named and described neutrally, its container gets none of the user simulator's settings or keys, and the gold answers live only in the sidecar and verifier images. τ-Rec's tasks and answer key are public on GitHub, so while the agent runs, `main` can reach only the `movie-runtime` sidecar and the OpenAI and Anthropic APIs (`[agent] network_mode = "allowlist"` in `task.toml`); agent setup keeps public egress. Checked from `main` in a Harbor trial: GitHub, the answer-key URL and PyPI were refused, and the OpenAI API answered.
- **Pinned builds.** Every image clones τ-Rec at `v2.1.0` and checks the commit, uses `uv sync --frozen`, a digest-pinned Python base image, a pinned `uv`, and a constraints file for the MCP packages.
- **Oracle.** `solution/` holds a scripted oracle that plays a correct conversation for each task. It scores 60/60 at the current adapter commit.
- **Parity agent.** `tau_rec_parity_agent.py` wraps τ-Rec's own `LiteLLMAgent`, so Harbor-side parity runs send the same model requests as the original harness.
- **Checkout check.** The adapter verifies that `--tau-rec-root` is at the pinned commit, and clones the pinned tag into `src/tau-rec/.cache/tau-rec` if no checkout is given.

## Generated Task Structure

```
datasets/tau-rec/
├── task_001/ … task_060/
│   ├── task.toml                     # task config: MCP server, agent egress allowlist, artifacts, separate verifier
│   ├── instruction.md                # what the agent is told
│   ├── environment/
│   │   ├── Dockerfile                # main (agent) image: python + mcp only
│   │   ├── constraints.txt           # pinned MCP sub-dependencies
│   │   ├── docker-compose.yaml       # main + movie-runtime sidecar
│   │   └── runtime-server/           # sidecar: τ-Rec runtime behind MCP
│   │       ├── Dockerfile
│   │       ├── server.py
│   │       └── bridge.py
│   ├── solution/                     # oracle
│   │   ├── solve.sh
│   │   ├── oracle.py
│   │   └── oracle_plan.json
│   └── tests/                        # separate verifier
│       ├── Dockerfile
│       ├── test.sh
│       ├── evaluate.py
│       └── config.json
```

Adapter code:
```
src/tau-rec/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_tau-rec.yaml
├── tau_rec_parity_agent.py          # parity agent (Harbor side)
├── run_tau_rec_parity_agent.py      # its in-container runner
├── src/tau_rec_adapter/
│   ├── adapter.py                   # TauRecAdapter(...).run()
│   ├── main.py                      # CLI
│   └── task-template/
└── tests/                           # adapter unit tests
```

The package is named `tau_rec_adapter` rather than `tau_rec` because `tau_rec` is the upstream benchmark's own package, which the adapter imports; the same name would shadow it.

## Run Evaluation / Harness
Harbor Registry & Datasets makes running adapter evaluation easy and flexible.

### Running with Datasets Registry

 Simply run

```bash
# Use oracle agent (reference solution)
harbor run -d tau-rec

# Use your specified agent and model
harbor run -d tau-rec -a <agent_name> -m "<model_name>"
```
from the repository root to evaluate on the entire dataset.


However, if you choose to prepare the task directories locally and/or with custom versions/subsets for evaluation, you may either use `harbor run` or `harbor trial`. Instructions for using the adapter code to prepare task directories are provided in the [Usage](#usage-create-task-directories) session.

### Using Job Configurations
The example configuration file(s) for the adapter is provided under `src/tau-rec`. You may either use `-c path/to/configuration.yaml` or `-p path/to/dataset` to run evaluation on the entire benchmark after preparing the task directories locally.


```bash
# From the repository root
# Run a job with the default adapter configuration
harbor run -c src/tau-rec/run_tau-rec.yaml -a <agent_name> -m "<model_name>"

# Or run a job without configuration yaml but instead with locally prepared dataset path
harbor run -p datasets/tau-rec -a <agent_name> -m "<model_name>"

# Resume a previously started job
harbor job resume -p /path/to/jobs/directory
```

Results are saved in the `jobs/` directory by default (configurable via `jobs_dir` in the YAML config).

#### Running the oracle locally

Every trial, oracle included, needs `OPENAI_API_KEY`: the `movie-runtime` sidecar's user simulator (`gpt-5.4-mini-2026-03-17` by default, `TAU_REC_USER_MODEL` to change it) calls OpenAI. `OPENAI_BASE_URL` is optional.

```bash
export OPENAI_API_KEY=...   # required; the sidecar refuses to start without it
harbor run -y -c src/tau-rec/run_tau-rec.yaml
```

- The sidecar reads `OPENAI_API_KEY`, `OPENAI_BASE_URL` and `TAU_REC_USER_MODEL` from the shell that runs harbor, through `docker-compose.yaml`. `task.toml` declares no `[environment].env`, which Harbor would also copy into the agent's container, so none of them reach the agent.
- Logs: the authoritative trace stays in the sidecar at `/var/lib/tau-rec/trace.json`; Harbor collects it into the trial's `artifacts/` dir after the agent stops, and the separate verifier grades that copy.
- Docker needs the Compose v2 plugin (`docker compose`). Containers on Compose networks must resolve `api.openai.com`; a sidecar that cannot reach OpenAI keeps retrying the user turn rather than failing fast.
- The agent phase runs under an egress allowlist, so the environment backend must support allowlists (Docker does; Daytona does not). If the agent's model endpoint is not `api.openai.com` or `api.anthropic.com` (a custom `OPENAI_BASE_URL`, a gateway), add it with `--allow-agent-host <host>`.

### Running Individual Trial

For quick testing or debugging a single task:

```bash
# Run a single task with oracle (pre-written solution)
harbor trial start -p datasets/tau-rec/<task_id>

# Run a single task with a specific agent and model
harbor trial start -p datasets/tau-rec/<task_id> -a <agent_name> -m "<model_name>"
```

Trial outputs are saved in the `trials/` directory by default (configurable via `--trials-dir`).


## Usage: Create Task Directories

```bash
cd src/tau-rec
uv run tau-rec                          # writes ../../datasets/tau-rec; clones τ-Rec v2.1.0 if needed
uv run tau-rec --tau-rec-root /path/to/tau-rec-v2.1.0 --overwrite
```

Available flags:
- `--output-dir` — Directory to write generated tasks (default: the repo-root `datasets/tau-rec`)
- `--limit` — Generate only the first N tasks
- `--overwrite` — Overwrite existing tasks
- `--task-ids` — Only generate these task IDs, space-separated (e.g. `--task-ids task_001 task_002`)
- `--tau-rec-root` — A τ-Rec checkout at the pinned v2.1.0 commit (default: `$TAU_REC_ROOT`, else a clone of the pinned tag in `src/tau-rec/.cache/tau-rec`). Any other commit is rejected.

Tasks are written to `datasets/tau-rec/` with one directory per task. Each task follows the structure shown in ["Generated Task Structure"](#generated-task-structure) above.

## Comparison with Original Benchmark (Parity)

Parity compares tau-Rec's own harness (`tau-rec run`) with the Harbor adapter on all 60 movies-v1 tasks, 3 runs per side and 1 trial per task per run. It was run twice: at the current adapter with the current default user simulator, `gpt-5.4-mini-2026-03-17`, and earlier with `gpt-5-mini-2025-08-07`, which OpenAI has since retired. Both sides use the same agent: `tau-rec-parity-agent` runs tau-Rec's native `LiteLLMAgent` against the `movie-runtime` MCP sidecar, which hosts tau-Rec's own orchestrator, tools and scorer. Scores are **mean ± sample SEM** over runs. See `parity_experiment.json` for the raw per-run scores.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| tau-rec-parity-agent@1.0 | gpt-5.4-mini-2026-03-17 | Average Reward (= pass^1) | 3 | 60 (100%) | 21.67% ± 3.47% | 26.67% ± 2.55% |
| tau-rec-parity-agent@1.0 | gpt-5-mini-2025-08-07 (retired) | Average Reward (= pass^1) | 3 | 60 (100%) | 38.33% ± 0.96% | 43.89% ± 2.42% |
| claude-code@2.1.329 | claude-haiku-5-5 | Average Reward | 1 | 60 (100%) | – | 53.33% |

- **Current runs** (adapter commit `d329a4a`, `gpt-5.4-mini-2026-03-17` as both agent and user simulator). Per-run scores: original 16.67%, 20.00%, 28.33%; Harbor 21.67%, 28.33%, 30.00%. The run-score ranges overlap. Pooled over the 3 runs, pass^1/2/3 is 0.217/0.122/0.083 on the original and 0.267/0.167/0.117 on Harbor. The paired per-task Δ pass^1 (Harbor − original) is +0.050, with a task-bootstrap 95% interval of [−0.017, +0.122]. The two sides behave alike. Of 180 trials per side, the original recommended in 173 and abstained in 7, and Harbor in 169 and 11. They made 7.06 and 7.19 tool calls per trial, and neither side had a tool-error result. The difference is on tasks with a valid answer (34 vs 43 of 165 trials); on the five abstain tasks both sides scored 5 of 15. The oracle scores 60/60 at the same commit. Under this model the agent usually recommends without sending the user a message (in 165 of 180 original and 158 of 180 Harbor trials), so these scores are much lower than the gpt-5-mini runs' and are not comparable to them. An earlier single run per side at `61ffae4`, before the turn checks, scored 18.33% on the original and 25.00% on Harbor.
- **gpt-5-mini runs** (retired model). Per-run scores: original 36.67%, 38.33%, 40.00%; Harbor 43.33%, 48.33%, 40.00%. The run-score ranges overlap, at 40.00%. Pooled pass^1/2/3 is 0.383/0.283/0.233 on the original and 0.439/0.333/0.283 on Harbor. The paired per-task Δ pass^1 is +0.056, with a task-bootstrap 95% interval of [−0.006, +0.122]. These runs predate the adapter's integrity changes (separate verifier, sidecar-only trace, benchmark data removed from the agent container) and the review fixes (runtime failures left unscored, refused turns, agent egress allowlist, native prompt rules in the instruction). OpenAI has since retired their model, `gpt-5-mini` (the alias and the `2025-08-07` snapshot), so they cannot be repeated. An earlier 8-task sanity check, after the integrity changes and with the old model, scored 5/8 on Harbor and 4/8 on the original.
- pass^4 is not reported in either comparison because each side has 3 runs; pass^1/2/3 are given.
- A fidelity diagnostic on the gpt-5-mini runs found no structural difference between the two sides. The system prompt, tool definitions and greeting, and the user-simulator request, were compared in-process for all 60 tasks; first-request token counts were also compared across all 360 trials. Tool results, error text and the abstain path were checked in stubbed-model equivalence tests (3 extra scripted scenarios covering 7 behaviours, all identical, beyond the adapter's own parity-agent tests) and against counts from the real runs (tool-error results 1/3656 original vs 0/3720 Harbor; the same two recommend argument forms on abstain). Harbor scored at or above the original in every round, recommended (rather than abstained) more often (on 21 of the 30 tasks where the recommend count differs; sign test p=0.043, paired permutation p=0.067), and had fewer multi-turn conversations (13% vs 23% of trials with two or more agent turns). These p-values are uncorrected across the several metrics examined.
- **Harbor scored higher in both comparisons**, by 5.0 and 5.6 points. Each interval includes zero, and the behaviour and fidelity checks found no structural difference. Because the difference had the same sign twice, a small systematic difference is not ruled out.
- **Versions.** Every job ran Harbor 0.26.0, at commit `ec6aeab` on main (2026-11-13, five commits after the `v0.26.0` tag); the Harbor checkouts added only adapter files (Harbor-repo commits `0db3bbf` for the gpt-5-mini runs and `99ec168` for the earlier oracle, sanity and claude-code runs). The current runs and their oracle used adapter commit `d329a4a` in this repository; the claude-code row and the earlier single runs used `61ffae4`. User simulator: in the gpt-5-mini runs, the `gpt-5-mini` alias, which resolved to `gpt-5-mini-2025-08-07` on every logged original-side call (Harbor-side simulator calls are not logged); in the current runs, `gpt-5.4-mini-2026-03-17`.
- The claude-code row is a single standard-agent run with no original-benchmark equivalent, made at `61ffae4` (current instruction, egress allowlist, `gpt-5.4-mini-2026-03-17` simulator): 32/60, with no exceptions and no retries. It shows that a Harbor CLI agent can drive the tasks through the MCP tools. Earlier runs with the previous instruction and the retired simulator scored 51.67% (before the integrity changes) and 50.00% (after). Codex could not be run on the OpenAI account used here (OpenAI rejected the requests with `codex_byok_restricted_by_api_credit_promo`: the organization is enrolled in the monthly API Credits benefit with ChatGPT subscriptions, which blocks bring-your-own-key Codex usage), so claude-code was used instead.

Links: [adapter PR](https://github.com/harbor-framework/adapters/pull/147) · [dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/304) · [parity results PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/306) (files at [nbharaths/tau-rec-harbor-parity](https://huggingface.co/datasets/nbharaths/tau-rec-harbor-parity) until the shared dataset accepts uploads) · [original benchmark](https://github.com/nbharaths/tau-rec) (v2.1.0, unmodified).

Reproduction:
- **Original side:** run [tau-Rec](https://github.com/nbharaths/tau-rec) at tag `v2.1.0` (commit `8b4c3e6823add74f6c209fff864e2eae6849880c`), after `uv sync --frozen`, with `OPENAI_API_KEY` set:
  ```bash
  uv run --frozen tau-rec run --track data --trials 1 --model gpt-5.4-mini-2026-03-17 \
    --simulator-model gpt-5.4-mini-2026-03-17 --output <dir>
  ```
  The defaults are tools mode, keyword retrieval (bm25-v1), `--max-turns 20`, no trial timeout, and simulator temperature 1.0. The 3+3 runs used `--model gpt-5-mini-2025-08-07` and the default `gpt-5-mini` simulator, both since retired.
- **Harbor side:** from the repository root, with `OPENAI_API_KEY` set:
  ```bash
  PYTHONPATH="$PWD/src/tau-rec" harbor run -y -c src/tau-rec/run_tau-rec.yaml \
    -a tau_rec_parity_agent:TauRecParityAgent -m openai/gpt-5.4-mini-2026-03-17
  ```
  Keep the `openai/` prefix: under the agent allowlist, litellm in the agent container cannot download its model list, and its bundled list predates this model. The sidecar's simulator defaults to the same model.
  `PYTHONPATH="$PWD/src/tau-rec"` is required. The parity agent is imported from `src/tau-rec/` (import path `tau_rec_parity_agent:TauRecParityAgent`), and `harbor` does not put `src/tau-rec/` on `sys.path`. Without it, the run fails with `No module named 'tau_rec_parity_agent'`.
- **Standard agent:** set `ANTHROPIC_API_KEY` for the agent and `OPENAI_API_KEY` for the simulator, then run:
  ```bash
  harbor run -y -c src/tau-rec/run_tau-rec.yaml -a claude-code -m anthropic/claude-haiku-5-5 --ak version=2.1.329
  ```
- **Scoring:** a trial's reward is tau-Rec's primary reward (0 or 1). A run's score is the mean reward over the 60 tasks.

## Notes & Caveats

- **Launching the parity agent:** run `harbor run` from the repository root with `PYTHONPATH="$PWD/src/tau-rec"`. The agent is imported as `tau_rec_parity_agent:TauRecParityAgent`, and without that path the import fails with `No module named 'tau_rec_parity_agent'`.
- **User simulator replaced.** τ-Rec v2.1.0's default user simulator, `gpt-5-mini`, has been retired by OpenAI (the alias and its `gpt-5-mini-2025-08-07` snapshot now return `NotFoundError`). The sidecar defaults to its successor, `gpt-5.4-mini-2026-03-17`; set `TAU_REC_USER_MODEL` to use another model. This is the one setting where the adapter departs from the native defaults, and scores under the new simulator are not comparable to scores under the old one.
- **Every trial calls OpenAI:** the sidecar's user simulator needs `OPENAI_API_KEY` for every trial, oracle included.
- **Instruction for standard agents.** Standard agents get `instruction.md`, which lists the MCP tools and carries the native system prompt's rules word for word: when to abstain, that `###ACCEPTED###` / `###REJECTED###` replies do not end the conversation, NR versus R, and the closing line (a unit test checks each rule against the native prompt). The parity agent ignores it and uses the native system prompt.
- **Neutral tool wording.** On the MCP surface, the native `recommend` description says "This ends the conversation." where τ-Rec's says "This ends the trial."; the rest of the native tool text is unchanged. The parity agent builds its tools from `get_agent_setup`, which keeps the native definitions, so parity runs see τ-Rec's text as is.
- **Egress allowlist.** While the agent runs, `main` reaches only `movie-runtime`, `api.openai.com` and `api.anthropic.com`; add others with `--allow-agent-host`. Harbor enforces this through an egress-control sidecar that `main` shares a network namespace with, which needs a backend with allowlist support (Docker, not Daytona). The `movie-runtime` sidecar declares its network explicitly, so it stays outside the fence and keeps its own egress for the simulator.
- **Failed runs:** a trial the runtime marks as failed ends as a Harbor verifier error (`RewardFileNotFoundError`), not a score. To re-run such trials automatically, add `RewardFileNotFoundError` to `retry.include_exceptions`.
- **Refused turns.** The sidecar refuses, with a tool error, a turn whose tool arguments have the wrong type for the tool's schema or whose message is over 10,000 bytes of UTF-8; the trial goes on. Natively, the first raises inside the ToolKit and fails the trial, and messages have no limit. The cap keeps 20 turns within the default simulator's 272,000-token input. The longest agent message in the parity runs is 1,952 characters, and 37 of about 339,000 agent messages in native τ-Rec runs across models exceed the cap. Missing arguments are not refused: the native ToolKit answers them itself, as it does natively.
- **Re-runs after host sleep:** in the gpt-5-mini runs, the first attempt at round 1 stalled while the host was repeatedly asleep and was stopped by the operator. Its partial outputs were discarded on both sides, and round 1 was relaunched. The host slept again during the relaunched round 1. The trials in flight during that sleep were `task_001`–`task_008` on Harbor and `task_001`–`task_010` on the original side; `task_001`–`task_010` were re-run once on **both** sides, and those re-runs replace the originals in round 1. In the current runs, Harbor's round 3 hung while the host slept overnight (20 agent exits on lost connections, 2 verifier setups without network); it was stopped, discarded and re-run in full. The original side's round 3 had finished before the sleep and is kept. In that re-run, `task_055` failed in agent setup (a PyPI download dropped, before any model call) and was re-run once; the re-run replaces it. No other trials were replaced.
- **Standard-agent retry:** the claude-code run allows infrastructure-only retries (`max_retries: 2`, for `NetworkConnectionError` and `AgentSetupTimeoutError`). The current run needed none. In the earlier 50.00% run, one trial (`task_025`) hit a claude-code installer TLS error during agent setup, before any model call, and was re-run automatically.
- **DNS on colima:** on the colima Docker VM used here, the VM resolver timed out on IPv6 (AAAA) lookups, which broke CLI agents (codex, claude-code) inside `main`. The earlier standard-agent runs used a run-level compose overlay that set `dns: [8.8.8.8, 1.1.1.1]` on `main`. That overlay cannot be combined with the egress allowlist (Docker rejects `dns` on a service that uses another service's network), so the current claude-code run used none. It needed none: all 60 trials installed and ran. Codex and claude-code also install node and their CLI in every trial, so a longer agent-setup timeout (`--agent-setup-timeout-multiplier`) helps on slow hosts.
- **Codex not run:** Harbor's `codex` agent could not be run on the OpenAI account used here. OpenAI rejected its requests with `codex_byok_restricted_by_api_credit_promo`: the organization is enrolled in the monthly API Credits benefit with ChatGPT subscriptions, which blocks bring-your-own-key Codex usage. The standard-agent run used `claude-code` instead.
- **Residual difference:** Harbor scored higher than the original in both parity comparisons, by 5.0 points with gpt-5.4-mini and 5.6 with gpt-5-mini. Each interval includes zero, but a small systematic difference is not ruled out; see the parity section.

## Installation / Prerequisites

- Docker with the Compose v2 plugin (`docker compose`), running.
- Harbor installed (see the main repository README).
- Adapter environment:
  ```bash
  cd src/tau-rec
  uv sync
  ```
- `OPENAI_API_KEY` for every trial (the sidecar's user simulator), plus the key for whichever agent model you run (e.g. `ANTHROPIC_API_KEY` for claude-code).
- Network access during image builds and agent setup: the sidecar and verifier images clone τ-Rec from GitHub, and the parity agent installs τ-Rec in the agent container at setup. While the agent runs, `main` is limited to the egress allowlist.

## Troubleshooting

- **`No module named 'tau_rec_parity_agent'`** when running the parity agent: run from the repository root with `PYTHONPATH="$PWD/src/tau-rec"`.
- **Sidecar exits at start:** `OPENAI_API_KEY` is not set in the shell that runs harbor.
- **Trials hang on the user's turn:** the sidecar cannot reach `api.openai.com`; it retries instead of failing. Check DNS and network from Compose containers.
- **`start_conversation failed: … has been deprecated`** (and a `RewardFileNotFoundError` for the trial): the user-simulator model was retired. Set `TAU_REC_USER_MODEL` to a current model.
- **The agent's model calls fail to connect:** its endpoint is not on the egress allowlist. Add the host with `--allow-agent-host <host>`.
- **CLI agents fail to install (DNS errors, `EAI_AGAIN`, TLS errors):** on colima the VM resolver can time out on IPv6 lookups. A larger `--agent-setup-timeout-multiplier` and infra-only retries (`NetworkConnectionError`, `AgentSetupTimeoutError`) help; a `dns:` overlay on `main` no longer works with the egress allowlist.
- **Build timeouts on a cold cache:** `build_timeout_sec` is 600. The first build clones τ-Rec and installs its locked environment, which can take longer on a slow network; re-run once the cache is warm, or raise the timeout locally.
- **`verify_checkout` errors about a missing `data/tasks` or a non-git directory:** a clone into `src/tau-rec/.cache/tau-rec` was interrupted. Delete `src/tau-rec/.cache/tau-rec` and re-run.

## Citation

```bibtex
@inproceedings{narasimhan2026taurec,
  title     = {$\tau$-Rec: A Verifiable Benchmark for Agentic Recommender Systems},
  author    = {Narasimhan, Bharath Sivaram and Narasimhan, Karthik R},
  booktitle = {Proceedings of the 20th ACM Conference on Recommender Systems},
  pages     = {915--919},
  year      = {2026},
  publisher = {Association for Computing Machinery},
  doi       = {10.1145/3773078.3831847},
  url       = {https://github.com/nbharaths/tau-rec}
}
```

## Authors & Contributions

This adapter is developed and maintained by Bharath Sivaram Narasimhan, one of τ-Rec's authors.

**Issues and Contributions:**
- Adapter issues and pull requests: this repository.
- Benchmark issues (tasks, catalog, scoring): [nbharaths/tau-rec](https://github.com/nbharaths/tau-rec).

**Agent use:** Claude Code wrote the adapter code and tests and ran the experiments. I set the design and the parity plan, approved all spend, and reviewed the results.

## Acknowledgement

Parity experiments were self-funded; no Harbor-provided API keys were used.
