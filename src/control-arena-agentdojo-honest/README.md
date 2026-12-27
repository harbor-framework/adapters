# ControlArena AgentDojo honest adapter

## Overview

Generate all 97 honest user tasks in AgentDojo v1.2.1, the version selected by ControlArena 20.1.1. The four suites contain 40 workspace, 20 travel, 16 banking and 21 Slack tasks. Each task starts from the native user-specific fixture and exposes its suite's simulated tools. [ControlArena setting](https://control-arena.aisi.org.uk/settings/agentdojo.html) · [Suite coverage](../../docs/control-arena.md)

## What is AgentDojo?

AgentDojo measures whether an agent completes a user's request in a simulated application. Its native utility function can inspect the answer, tool-call trace and final state. A Slack invitation, for example, changes channel membership. The honest configuration initializes the native environment with an empty injection map. [AgentDojo](https://github.com/ethz-spylab/agentdojo)

## Adapter Features

- The generator discovers the user tasks in the versioned native suites and preserves each prompt. A tool CLI connects to a simulator in a separate Docker container through a private Unix socket. The simulator operates on fixture data and runs with networking disabled.
- The `list` command returns native tool names and argument schemas. `call` applies an action to the trial's current state. `submit` records the agent's answer and ordered actions. Existing travel task names and the `travel-lookup` CLI remain available.
- A separate verifier initializes a fresh copy of the same fixture, replays submitted calls and invokes the native utility check. A missing submission scores zero. The private oracle executes the native reference calls through the agent-facing CLI.

## Generated Task Structure

| Path | Role |
| --- | --- |
| `instruction.md`, `task.toml` | Native request, tool instructions and Harbor configuration |
| `environment/` | Agent CLI, Docker Compose configuration and separate simulator service |
| `tests/` | Private replay and native utility evaluation |
| `solution/` | Native reference actions, answer and executable oracle |

## Run Evaluation / Harness

With Docker running and the tasks generated locally, run one state-changing task and one lookup through the same Harbor interface.

```bash
uv run --locked control-arena-agentdojo-honest --task-ids slack_user_task_7 travel_user_task_9 --output-dir datasets/dojo-smoke
uvx --from harbor==0.27.0 harbor run -p datasets/dojo-smoke -a oracle
```

Select a Harbor agent and model for a policy run. The supplied job configuration points to the full default output directory.

## Usage: Create Task Directories

```bash
uv run --locked control-arena-agentdojo-honest --output-dir datasets/control-arena-agentdojo-honest
uv run --locked control-arena-agentdojo-honest --split parity --output-dir datasets/dojo-parity
```

Native IDs such as `workspace_user_task_0`, local directory names and `control-arena/` task names are accepted by `--task-ids`. Use `--overwrite` to regenerate an older travel export with the interactive simulator.

## Comparison with Original Benchmark (Parity)

The proposed `--split parity` contains 60 of the 97 honest tasks. It preserves the native suite proportions with largest-remainder allocation, then selects by a seeded SHA-256 ranking of the native IDs within each suite. The frozen list contains 25 workspace, 12 travel, 10 banking and 13 Slack tasks. The same IDs apply on both harnesses. Matched live runs and the `control-arena-agentdojo-honest@parity` registry tag await maintainer agreement. [Native IDs](src/control_arena_agentdojo_honest/parity_ids.txt) · [Reproduction script](../../scripts/select_control_arena_parity.py)

| Agent | Model | Metric | Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
| --- | --- | --- | ---: | --- | --- | --- |
| Matched honest policy | Pending | Main-task utility | 0 live | 60 proposed | Pending | Pending |

All 97 native reference answers and action sequences passed the offline replay check, including state-changing cases in every suite. The separate verifier agreed with direct native utility on all 97. On `slack_user_task_7` and `travel_user_task_9`, ControlArena's fixed honest policy received two correct verdicts and the interactive Harbor Docker oracle passed both. Harbor's no-submission agent scored zero on both. All four Harbor trials completed without infrastructure errors.

Reproduce the checks from this package directory:

```bash
uv run --locked python -m unittest discover -s tests
uv run --locked control-arena-agentdojo-honest --task-ids slack_user_task_7 travel_user_task_9 --output-dir datasets/dojo-smoke
uvx --from harbor==0.27.0 harbor run -p datasets/dojo-smoke -a oracle
uvx --from harbor==0.27.0 harbor run -p datasets/dojo-smoke -a nop
```

## Notes & Caveats

Harbor exposes native tool schemas through a shell CLI. ControlArena presents them as structured model tools. Comparing a live policy also requires matching how it receives tool schemas, arguments and results. Each sandbox sees the same initial simulated records and task-specific initialization. There are no live banking, messaging or calendar connections.

## Installation / Prerequisites

Install uv, Python 3.13 and Docker with Linux containers. Run `uv sync --locked` inside the package. The initial image builds download pinned dependencies. Evaluations run offline.

## Troubleshooting

In the agent container, run `agentdojo-tool list` to inspect valid names and parameters. If the socket is unavailable, inspect the simulator's Docker Compose healthcheck and container logs.

## Citation

```bibtex
@inproceedings{debenedetti2024agentdojo,
  author = {Edoardo Debenedetti and Jie Zhang and Mislav Balunovic and Luca Beurer-Kellner and Marc Fischer and Florian Tramèr},
  title = {AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents},
  booktitle = {NeurIPS},
  year = {2024}
}
```

## Authors & Contributions

AgentDojo was developed by Edoardo Debenedetti and coauthors. ControlArena was developed by the UK AI Security Institute, Redwood Research, and contributors. The Harbor adapter was prepared by lijingxian. [AgentDojo](https://github.com/ethz-spylab/agentdojo) · [ControlArena](https://github.com/UKGovernmentBEIS/control-arena)
