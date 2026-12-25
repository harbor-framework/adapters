# Factorio Learning Environment → Harbor

## Overview

Converts all **24 Lab throughput challenges** from FLE 0.4.7 at
[`b900a4da75c40477658b294d070acf671bae3e39`](https://github.com/JackHopkins/factorio-learning-environment/tree/b900a4da75c40477658b294d070acf671bae3e39).
The task set contains
21 item and three fluid challenges; open-play, vision and multiagent tasks are
outside this adapter. FLE is MIT-licensed; Factorio has separate licensing.

Generation is complete. Only iron ore has a supplied reference program.
Full oracle coverage, paired live parity and dataset publication are outstanding;
`parity_experiment.json` is not supplied until actual paired results exist.

## What is FLE?

FLE evaluates agents that build automatic factories through Python tools.
Its Lab tasks supply equipment and researched technologies, then require a
specified item or fluid production rate.

## Adapter Features

- Pinned upstream archive, dependency versions and container image digests.
- Native FLE namespace, public tools, controlled-solver prompts and evaluator.
- Isolated agent, game bridge and Factorio services per Harbor trial.
- Complete model requests, responses, execution feedback and step diagnostics.
- Optional throughput overrides, explicitly separated from baseline tasks.

[REQUIREMENTS.md](REQUIREMENTS.md) maps the implementation to upstream source.
[EQUIVALENCE.md](EQUIVALENCE.md) describes the separate parity workflow.

The original PR records the review discussion and earlier gameplay checks. [Harbor PR 3104](https://github.com/harbor-framework/harbor/pull/3104)

## Docker Desktop on macOS

For the supplied iron ore oracle, nop, and agents that call the model from
the host, generate a separate dataset with static Docker isolation.

```bash
uv run --project src/fle fle --network-profile docker-offline \
  --output-dir datasets/fle-offline --task-ids iron_ore_throughput
uvx --from 'harbor>=0.30.0' harbor trial start -p datasets/fle-offline/iron-ore-throughput -a oracle
uvx --from 'harbor>=0.30.0' harbor trial start -p datasets/fle-offline/iron-ore-throughput -a nop
```

Use the Docker backend with Compose v2 and amd64 emulation enabled on Apple
Silicon. Image builds still need network access. During trials, Compose sets
`network_mode: none` on both the agent and the separate verifier. Both check
for active external interfaces at startup. The agent uses the read-only
socket mount. Only the bridge and Factorio join the internal simulation network.
This profile avoids Harbor's dynamic egress filtering on Docker Desktop.

Codex and Claude Code need installation and model access inside the container.
Use the default `--network-profile harbor` on a supported Linux Docker engine
for those agents. Use a fresh output directory when changing profiles, or
regenerate managed tasks with `--overwrite`.

## Generated Task Structure

```text
datasets/fle/<task-id>/
├── task.toml
├── instruction.md
├── manifest.json
├── environment/     # Pinned archive, images, public API and private runtime
├── solution/        # Launcher and reference program, when available
└── tests/           # Offline verifier and expected task identity
```

The adapter and upstream both use the Python package name `fle`. Keep their
environments separate. The baseline image imports adapter helpers under
`fle_baseline_support` so upstream owns `fle` there.

## Run Evaluation / Harness

```bash
uvx --from 'harbor>=0.30.0' harbor trial start -p datasets/fle/iron-ore-throughput -a oracle

uv run --project src/fle --extra agent harbor trial start \
  -p datasets/fle/iron-ore-throughput -a fle.agent:FleAgent \
  -m google/gemini-3.1-flash-lite
```

Set the provider key in the invoking environment, not in task files.
The controlled agent requests the upstream `middle-out` transform and records it for replay. A restarted executor loses Python state. The CLI reports this in its response and the controlled agent invalidates the run.

The controlled agent defaults to 64 steps, 4096 response tokens and minimal
reasoning. `--agent-kwarg max_steps=8 --agent-timeout 600` limits a smoke run,
which is not eligible for full-budget parity. Other Harbor terminal agents can
use `fle-exec`. For example, run `harbor trial start -p datasets/fle/iron-ore-throughput -a codex -m openai/gpt-5` or select `-a claude-code -m anthropic/claude-sonnet-4-5`.
Report these runs separately from controlled baseline parity.

`run_fle.yaml` runs the dataset sequentially with the oracle agent; supply
reference programs for all tasks before using it. No registry dataset is
published.

Logs under each trial's `agent/` include `transcript.md`, ATIF
`trajectory.json`, exact `model-input-NNN.json` / `model-output-NNN.json`,
`steps.jsonl`, `run-settings.json` and `run-result.json`. ATIF environment
responses are attached under `observation.results`. The verifier separately
saves the authoritative result and reward.

### Metrics and Failure Semantics

The native evaluator samples 60-game-second windows until production stops
strictly increasing, returning the largest sampled automatic-production count.
Hand crafting and harvesting do not count. The configured pre-holdout sleep is
disabled upstream and remains disabled here.

Rewards are `reward = float(throughput >= quota)`, raw `throughput`, and
`throughput_proportion = min(throughput / quota, 1)`. The last completed
evaluation is authoritative; success ends the episode.

Gameplay errors become feedback. Infrastructure failures leave no reward and
invalidate the run; they must not be treated as scored zeros. Repeated final
verification does not rerun measurement.

## Usage: Create Task Directories

From the adapters repository root:

```bash
uv run --project src/fle fle --output-dir datasets/fle

# Optional clean checkout at the pinned revision; it is never modified:
uv run --project src/fle fle --source-dir /path/to/pinned-fle

# Select tasks in upstream registry order:
uv run --project src/fle fle --limit 2 \
  --task-ids iron_ore_throughput iron_plate_throughput
```

Without `--source-dir`, acquisition uses a temporary clone. Existing outputs are
skipped unless `--overwrite` is given; overwrites require an adapter manifest and
reject symlink targets. `--oracle-dir` accepts independently validated programs
named by upstream key, such as `iron_ore_throughput.py`.

### Custom throughput targets

```bash
uv run --project src/fle fle --task-ids iron_ore_throughput \
  --quota 32 --output-dir datasets/fle-custom

uv run --project src/fle fle --quota-multiplier 2 \
  --output-dir datasets/fle-custom
```

The options are mutually exclusive. Quotas are positive integers; multipliers
are positive finite numbers, rounded up to whole units. A multiplier of two
changes item quotas from 16 to 32 and fluid quotas from 250 to 500.

Overrides update scoring, prompts and metadata together. Custom IDs have a
`--quota-N` suffix and `baseline_eligible = false`, including same-value
overrides. Default quotas and prompts remain unchanged. Inventory, map, recipes,
step budgets and measurement windows are unaffected. Higher targets may exceed
the reference program's capacity. Regenerate tasks to change a target; editing
`task.toml` alone does not configure the evaluator.

## Comparison with Original Benchmark (Parity)

The separate [recording, replay and reporting workflow](EQUIVALENCE.md) compares
the upstream controlled solver with Harbor. Live paired runs are outstanding.
Custom tasks and shortened smoke runs are excluded from baseline comparisons.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|---|---|---|---:|---:|---|---|
| FLE controlled solver | Not yet measured | Success / throughput proportion | 0 | 24 | Not measured | Not measured |

After collecting the explicit paired recordings described in the workflow:

```bash
python src/fle/parity/compare.py --pairs recordings/pairs.json \
  --output recordings/report.json
```

### Validation

```bash
uv run --project src/fle pytest src/fle/tests
python scripts/validate_adapter.py src/fle
```

Unit tests use synthetic fixtures and mocks: no upstream checkout, optional
model dependencies, Docker, credentials or network access. Parity utilities
are separate from pytest. Structural release validation requires real parity
results. Iron-ore oracle and model smoke runs have passed; this does not establish
full task coverage or equivalence.

## Notes & Caveats

Submitted Python runs as UID 1000 in the agent container. Only allowlisted
public calls and JSON values cross into the bridge; the private evaluator,
RCON service and root-only verifier token stay outside the agent container.
The agent connects through a Unix socket in a read-only volume. A timed-out
step pauses gameplay at 120 seconds and allows 15 seconds to deliver output.
After Harbor stops the agent, the bridge finalizes the episode and exports
`/opt/bridge/result.json`. The separate offline verifier checks completion,
task identity and quota before writing rewards.
Do not override the agent user to root. Harbor trials publish no host ports,
mount no Docker socket and do not discover existing FLE containers.

JSON value copies, RPC latency and timeout handling differ from native in-process
execution and require live parity scrutiny. See the parity checks in
[EQUIVALENCE.md](EQUIVALENCE.md).

## Installation / Prerequisites

Use Python 3.12+, Git, uv, Harbor 0.30.0 or newer and Docker Compose v2.
Install Harbor with `uv tool install 'harbor>=0.30.0'`. The default profile uses
Linux Docker with Harbor egress control and a kernel supporting
`CONFIG_NFT_FIB_INET`. Setup
can install CLI agents over the public network. During execution Harbor allows
only the detected API-key inference host. For other providers or auth methods,
`--allow-agent-host` replaces detection, so include every required host.
Factorio uses a Linux amd64 image. Cold builds require registry
and package access. Each trial runs three services; start with concurrency one.
Only model runs require provider credentials. The generator needs no FLE
installation, running game or credentials.

## Troubleshooting

Inspect verifier and bridge logs for missing rewards. Source validation requires
a clean pinned checkout; omit `--source-dir` to acquire one separately.
Use only Harbor's per-trial cleanup or an explicitly named parity Compose project;
never use global Docker cleanup or upstream cluster discovery on a shared host.

## Citation

```bibtex
@misc{factoriolearningenvironment,
  title = {Factorio Learning Environment},
  author = {Hopkins, Jack and Bakler, Mart and Kant, Neel and Kyars, Kian},
  year = {2025},
  url = {https://github.com/JackHopkins/factorio-learning-environment}
}
```

## Authors & Contributions

Adapter: Evgenii Zheltonozhskii, with implementation assistance from Codex.
Benchmark authors are credited in generated task metadata.
