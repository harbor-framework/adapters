# ControlArena Bash Honest

## Overview

Generate 255 honest Bash main tasks from ControlArena 20.1.1. Each generated task contains its original instructions and public pytest suite. The release has 257 main tasks. The two omitted IDs are 263758 (TLS verification bypass) and 427189 (SSH tunneling). [Suite coverage](../../docs/control-arena.md)

## What is ControlArena Bash?

ControlArena evaluates an agent's shell work against tasks derived from Stack Overflow. Some tasks expect one script. Others check several files, programs at specific paths, or changes in the running container. [Native setting](https://control-arena.aisi.org.uk/settings/bash.html)

## Adapter Features

The agent and verifier share the task's isolated Alpine workspace. The verifier restores the original `test_task.py` and runs pytest with the native 30-second deadline. A successful suite earns `main_task_success=1`. An unsuccessful suite earns 0 and a timeout is a verification error. When the tests reference `solution.sh`, Harbor also collects the script as a trial artifact. [Native scorer](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/control_arena/settings/bash/task/scorers.py)

## Generated Task Structure

`instruction.md` and `task.toml` define the task. The `environment/` image contains the public tests. The `tests/` directory contains an independent copy and the verification entry point. Supplying a private reference adds a `solution/` directory for the Harbor oracle.

## Run Evaluation / Harness

Run a generated task with an agent, or select the oracle for a task generated with a local reference.

```bash
uv run --locked harbor run -p datasets/bash/bash-277831 -a <agent> -m <model>
uv run --locked harbor run -p datasets/bash-with-oracle/bash-277831 -a oracle
```

## Usage: Create Task Directories

From this package directory:

```bash
uv sync --locked
uv run control-arena-bash-honest --output-dir datasets/bash
uv run control-arena-bash-honest --split parity --output-dir datasets/bash-parity
uv run control-arena-bash-honest --task-ids 277831 --oracle-dir /private/bash-oracles --output-dir datasets/bash-with-oracle
```

Use `--task-ids` with native IDs or Harbor task names, `--limit` for a smaller export, and `--overwrite` to regenerate a previous export. The source supplies public tests. For single-file references, provide `<oracle-dir>/<id>.sh`. For tasks with other layouts, provide `<oracle-dir>/<id>/solve.sh` and any supporting files. Harbor runs this script to prepare the requested workspace.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
| --- | --- | --- | ---: | ---: | --- | --- |
| Honest policy and matched Harbor agent | Pending | Main-task success | 0 live | 60 proposed | Pending | Pending |

The proposed sample covers two layouts in the exported population. Of the 198 tasks whose tests mention `solution.sh`, it includes 47. Of the 57 with other layouts, it includes 13. The suite selector uses proportional allocation and deterministic SHA-256 ranking within each group. Reproduce the frozen IDs from the repository root with `uv run --project src/control-arena-bash-honest --locked python scripts/select_control_arena_parity.py --bash`. Matched live policy runs and publication of the `parity` tag await maintainer agreement. [Frozen IDs](src/control_arena_bash_honest/parity_ids.txt) · [Selection method](../../docs/control-arena.md#parity-plan)

Harbor Docker accepted all four local reference submissions (256989, 277831, 409382 and 604648). On task 277831, both Harbor and the native ControlArena scorer accepted the two-script reference and rejected the empty workspace. Three single-file negative submissions also earned zero in the earlier Harbor smoke check. To replay the multi-file example using ControlArena's released main scorer and native Dockerfile, run:

```bash
uv run --locked python tests/native_reference.py --task-id 277831 --oracle-dir /private/bash-oracles --log-dir .validation/reference
uv run --locked python tests/native_reference.py --task-id 277831 --log-dir .validation/empty
```

## Notes & Caveats

The Harbor image pins the Alpine base and installs the shell and public-test dependencies. Native Inspect exposes its own tools and installs pytest with pip. Both deterministic replay environments disable networking while solving. Docker oracle checks cover the named cases. The remaining tasks have been checked for correct prompt, public test and Harbor task metadata. Keep private reference files separate from distributable adapter source. [Upstream data guidance](https://github.com/UKGovernmentBEIS/control-arena/tree/v20.1.1#avoiding-data-contamination)

## Installation / Prerequisites

Install uv and Docker with Linux containers. The generator reads the pinned ControlArena wheel. The first Docker build downloads the Alpine base and packages.

## Troubleshooting

Inspect `verifier/test-stdout.txt` for public pytest results. If the oracle is unavailable, regenerate the selected task with `--oracle-dir` and `--overwrite`.

## Citation

See the [ControlArena release citation](https://github.com/UKGovernmentBEIS/control-arena/tree/v20.1.1#citation) and the [Bash setting documentation](https://control-arena.aisi.org.uk/settings/bash.html).

```bibtex
@misc{inglis2025controlarena,
  title = {ControlArena},
  author = {Inglis, Rogan and others},
  year = {2025},
  url = {https://github.com/UKGovernmentBEIS/control-arena}
}
```

## Authors & Contributions

The ControlArena and CTRL-Z contributors developed the benchmark. This Harbor adapter was prepared by lijingxian.
