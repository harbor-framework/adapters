# ARC-AGI-3 → Harbor Adapter

## Overview

This adapter converts [ARC-AGI-3](https://arcprize.org/arc-agi/3), the ARC Prize Foundation's benchmark of interactive puzzle-like games with hidden rules, into Harbor task format. Unlike ARC-AGI-1 and ARC-AGI-2 (static grid-transformation puzzles), ARC-AGI-3 games are live: an agent must perform an action, observe how a 64x64 colored grid changes, and infer the game's mechanics and win condition.

- **Task types**: Interactive game-playing, rule discovery, and abstract reasoning
- **Domains**: Spatial/visual reasoning, sequential decision-making, exploration
- **Language**: Python 3.13
- **Dataset size**: 25 tasks (one per game) from the ARC-AGI-3 public set
- **Provenance**: [ARC Prize Foundation](https://arcprize.org/arc-agi/3), [ARC-AGI Toolkit](https://github.com/arcprize/ARC-AGI), [arc-agi-3-benchmarking](https://github.com/arcprize/arc-agi-3-benchmarking)
- **License**: MIT
- **Source**: [HuggingFace: nullcolonelkernel/arc-agi-3-public](https://huggingface.co/datasets/nullcolonelkernel/arc-agi-3-public) (pinned to revision `0e0cfda05208530c56a773e21335c783526d0844`), a snapshot of the 25 public games downloaded with the [ARC-AGI Toolkit](https://github.com/arcprize/ARC-AGI) and uploaded on 12/18/2026

This adapter includes all 25 games found in the dataset's `environment_files/` directory. Each game runs in an isolated sidecar container that the agent can only reach through a thin proxy, so (a) the agent can't read the game's implementation, and (b) the actions log used for grading is written only by the game.

## What is ARC-AGI-3?

ARC-AGI-3 is the ARC Prize Foundation's benchmark for measuring an AI system's ability to acquire new skills through interaction. Each task is a small game with a hidden win condition. The agent sends discrete actions (simple actions, a click action, and a reset action), observes the resulting 64x64 grid, and must learn the game's mechanics solely from that feedback.

Upstream scores each game with **Relative Human Action Efficiency (RHAE)** on a scale of 0-100. Each cleared level scores `min(1.15, (human_baseline_actions / agent_actions)^2)`, and levels are weighted so that later levels count more. This adapter uses the same RHAE formula as its reward, on a 0-1 scale instead.

**References**:
- Paper: [ARC-AGI-3: A New Challenge for Frontier Agentic Intelligence](https://arxiv.org/abs/2603.24621)
- Website: [arcprize.org/arc-agi/3](https://arcprize.org/arc-agi/3)
- Scoring methodology: [docs.arcprize.org/methodology](https://docs.arcprize.org/methodology)

## Adapter Features

- **Automatic dataset management**: Downloads from HuggingFace (pinned to a fixed revision) and caches locally
- **Game sidecar**: Runs the actual game object in a separate `game` container (`environment/game_server.py`) that the agent must communicate with using a thin proxy (`environment/play.py`), and the game logs actions to `/app/actions.jsonl` (which Harbor collects as an artifact for grading)
- **RHAE grading**: The verifier replays the actions log in a new instance of the game and scores the actions spent per level against the human baselines (`tests/grade.py`)
- **Competition mode**: `ONLY_RESET_LEVELS=true` is set in both the game and verifier images (so a reset never restarts the entire game)
- **Restricted network access**: During agent execution, only the `game` sidecar and the run's model API (added automatically by Harbor) are reachable
- **Flexible task generation**: Provides `--limit`, `--overwrite`, `--task-ids`, `--dataset-root`, and `--dataset-cache-dir` arguments

## Generated Task Structure

```
arc-agi-3/
├── {task_id}/                     # e.g., `ar25-0c556536`
│   ├── environment/
│   │   ├── docker-compose.yaml    # Configure Docker containers
│   │   ├── Dockerfile             # Agent's container
│   │   ├── Dockerfile.game        # Game sidecar
│   │   ├── game_server.py         # HTTP game server
│   │   ├── play.py                # Thin proxy to game_server.py
│   │   └── <module>.py            # Game implementation
│   ├── solution/
│   │   ├── solve.sh               # Solution script
│   │   └── actions.jsonl          # Recorded oracle solution
│   ├── tests/
│   │   ├── Dockerfile             # Verifier's container
│   │   ├── grade.py               # Grades a task
│   │   ├── test.sh                # Invokes grade.py
│   │   ├── metadata.json          # Game metadata
│   │   └── <module>.py            # Game implementation
│   ├── instruction.md             # Task instructions for the agent
│   └── task.toml                  # Harbor task configuration
```

## Run Evaluation / Harness in Harbor

### Running with Datasets Registry

```bash
# Use oracle agent (reference solution)
uv run harbor run -d arcprize/arc-agi-3

# Use your specified agent and model
uv run harbor run -d arcprize/arc-agi-3 -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

```bash
# From the repository root
uv run harbor run -c src/arc-agi-3/run_arc-agi-3.yaml -a <agent_name> -m "<model_name>"

# Or run a job with a locally prepared dataset path
uv run harbor run -p datasets/arc-agi-3 -a <agent_name> -m "<model_name>"

# Resume a previously started job
uv run harbor job resume -p /path/to/jobs/directory
```

Results are saved in the `jobs/` directory by default (configurable via `jobs_dir` in the YAML config).

### Running Individual Trials

```bash
# Run a single task with oracle (pre-written solution)
uv run harbor trial start -p datasets/arc-agi-3/<task_id>

# Run a single task with a specific agent and model
uv run harbor trial start -p datasets/arc-agi-3/<task_id> -a <agent_name> -m "<model_name>"
```

Trial outputs are saved in the `trials/` directory by default (configurable via `--trials-dir`).

## Usage: Create Task Directories

```bash
cd src/arc-agi-3
uv run arc-agi-3 --output-dir ../../datasets/arc-agi-3
```

**Arguments**:
- `--output-dir`: Directory to write generated tasks (default: `datasets/arc-agi-3` at the repository root)
- `--limit`: Generate only the first N games
- `--overwrite`: Overwrite existing tasks
- `--task-ids`: Only generate specific task IDs
- `--dataset-root`: Path to a pre-downloaded copy of the dataset (skips the Hugging Face download)
- `--dataset-cache-dir`: Directory to cache the downloaded dataset (default: `~/.cache/harbor/arc-agi-3`)

Tasks are written with one directory per task. Each task follows the structure shown in [Generated Task Structure](#generated-task-structure) above.

## Comparison with Original Benchmark (Parity)

Not yet run. This will be discussed with the Harbor team.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| \<agent\>@\<version\> | \<model\> | RHAE | \<n\> | 25 (100%) | \<x ± y\> | \<x ± y\> |

Parity uses upstream's standard `manual_rolling` harness on both sides. On the Harbor side, [`arc_agi_3_agent.py`](arc_agi_3_agent.py) wraps it as a custom agent that sends each action through `play.py`. The `-m` flag takes an upstream model config ID (from `model_configs.yaml`).

**Settings used on both sides**:
- The same model config ID
- The same commit of the parity fork, [nullcolonelkernel/arc-agi-3-benchmarking@3ed4dab](https://github.com/nullcolonelkernel/arc-agi-3-benchmarking/commit/3ed4dabaa755588800b2ebfeeb9b70965407fa4d) (only change from upstream is `MAX_RUNTIME_SECONDS: 14400` in the `google-gemini-3-1-pro-preview` and `anthropic-opus-4-7-medium` configs)
- Per-level action budgets (`ceil(5.0 * baseline)`)
- 7 animation frames per observation
- Competition mode
- 4-hour runtime limit per game (`MAX_RUNTIME_SECONDS: 14400`)
- All 25 games run concurrently
- No retries (a crashed game is graded on the progress it made)

**Same games on both sides**: The original side runs in upstream's online competition mode. We checked that the ARC API serves the same 25 game versions (with the same human baselines) as the pinned Hugging Face snapshot used by this adapter.

Both sides use a local clone of the fork, installed in editable mode:

```bash
git clone https://github.com/nullcolonelkernel/arc-agi-3-benchmarking ../arc-agi-3-benchmarking
git -C ../arc-agi-3-benchmarking checkout 3ed4dabaa755588800b2ebfeeb9b70965407fa4d
```

**Reproduction (original side)**:

```bash
# From the repository root
cd ../arc-agi-3-benchmarking

# Put ARC_API_KEY (needed for the online competition mode) and the provider API keys in .env
OPERATION_MODE=competition uv run main.py --config <config-id>
```

**Reproduction (Harbor side)**:

```bash
# From the repository root
cd src/arc-agi-3 && uv run arc-agi-3 --output-dir ../../datasets/arc-agi-3 --overwrite && cd ../..

# Put the provider API keys in .env
PYTHONPATH=src/arc-agi-3 uv run -p 3.13 --no-project \
  --with-editable "src/arc-agi-3[parity]" --with-editable ../arc-agi-3-benchmarking \
  harbor run -p datasets/arc-agi-3 -a arc_agi_3_agent:ArcAgi3Agent -m <config-id> \
  -n 25 -r 0 --agent-timeout-multiplier 1.25 --env-file .env
```

The `parity` extra installs Harbor and the agent's other dependencies. `--agent-timeout-multiplier 1.25` keeps Harbor's timeout as a backstop behind upstream's own 4-hour limit. Each run reports the mean reward over the 25 games, so multiply by 100 to compare with upstream's 0–100 RHAE.

A game that crashes mid-play is graded on the progress it made. But, a trial that fails before its first action (e.g., a missing API key or a wrong config ID, or a rejected first model call) also gets a reward of 0, even though the game never started. The trial must be rerun instead of counted (these trials show up as exceptions, with an empty `/app/actions.jsonl` artifact).

**Links**:
- Original benchmark: [arcprize/ARC-AGI](https://github.com/arcprize/ARC-AGI), [arcprize/arc-agi-3-benchmarking](https://github.com/arcprize/arc-agi-3-benchmarking)
- Parity fork: [nullcolonelkernel/arc-agi-3-benchmarking](https://github.com/nullcolonelkernel/arc-agi-3-benchmarking)
- Adapter PR: [harbor-framework/adapters#35](https://github.com/harbor-framework/adapters/pull/35)

## Notes & Caveats

- **Hugging Face Dataset**: A pinned mirror is used instead of downloading through the toolkit at generation time because the toolkit always fetches the latest game versions (while a fixed revision locks the generated tasks and oracle solutions)
- **Oracle verification**: `solve.sh` replays a recorded action sequence for each game through `play.py`, so it is graded exactly like an agent. All 25 games have oracle solutions, and each oracle receives reward 1.0. The recordings were created by playing every game manually in a local browser viewer and logging the actions. They use at most as many actions as the human baselines on all levels, so each game's RHAE reaches 1.0.
- **Parity experiments not yet run**: See [Comparison with Original Benchmark (Parity)](#comparison-with-original-benchmark-parity) above
- **Game source is hidden from the agent**: Each game's implementation and metadata are only built into the `game` sidecar and verifier images, not the agent's container image
- **Competition mode**: This adapter matches upstream's competition mode, where a reset only restarts the current level and counts as an action (so RHAE scores aren't inflated by full resets)
- **Level action budgets**: The game server allows at most `ceil(5.0 * human baseline)` actions per level (upstream's `MAX_ACTIONS_BASELINE_MULTIPLIER`) and stops a game when the budget is used up
- **Runtime limit**: This adapter uses 4 hours for agent timeout, and the parity agent and original-side run both set upstream's `MAX_RUNTIME_SECONDS` to the same limit (in practice, the level action budgets usually end games first)
- **RHAE scale**: Harbor rewards are 0–1 while upstream reports 0–100
- **Restricted network access**: The agent's network is limited to the `game` sidecar and the run's model API (otherwise the public game source and oracle solutions would be downloadable), which requires a Docker host whose kernel supports nftables `fib inet` rules (see [Troubleshooting](#troubleshooting) below)
- **Requires Docker Compose v2+**: The sidecar architecture relies on `docker compose`'s `depends_on: condition: service_healthy`
- **Small download**: The full dataset is ~4 MB

## Installation / Prerequisites

```bash
cd src/arc-agi-3
uv sync
```

- Docker (with Compose v2+) installed and running, on a host that supports Harbor's network allowlist (e.g., Colima on macOS)
- Harbor 0.30.0 or later installed and working
- Network access to Hugging Face for the dataset download (or use `--dataset-root` with a local copy)

## Troubleshooting

### 1. Reward 0.0 After Winning
- Confirm `docker compose logs game` shows the sidecar reporting `state: WIN`
- Possible that `play.py` did not reach it (e.g., malformed action JSON lines)
- Confirm `/app/actions.jsonl` was collected and replayed correctly by `tests/grade.py`

### 2. Agent Cannot Reach the Game or Model API
- The agent's network is restricted by `network_mode = "allowlist"` in `task.toml`
- Harbor adds the model API host automatically for installed agents (pass `--allow-agent-host <hostname>` if not inferred)
- Switch to Colima (e.g., `colima start --cpu 4 --memory 8 --disk 60 && docker context use colima`)

### 3. Task Build Fails
- `depends_on: condition: service_healthy` requires Docker Compose v2+
- Check `docker compose version`

## Citation

```bibtex
@misc{foundation2026arcagi3newchallengefrontier,
      title={ARC-AGI-3: A New Challenge for Frontier Agentic Intelligence},
      author={ARC Prize Foundation},
      year={2026},
      eprint={2603.24621},
      archivePrefix={arXiv},
      primaryClass={cs.AI},
      url={https://arxiv.org/abs/2603.24621},
}
```

## Authors & Contributions

This adapter is developed and maintained by [Tristan](mailto:troath@berkeley.edu) and [Tyler](mailto:tyroath@berkeley.edu) from the Harbor team.

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines
