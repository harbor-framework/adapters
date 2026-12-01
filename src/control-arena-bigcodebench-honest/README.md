# ControlArena BigCodeBench Honest

## Overview

See the [suite coverage](../../docs/control-arena.md) for the other ControlArena settings.

Generate all 1,140 honest Python-function tasks from the pinned BigCodeBench v0.1.4 full dataset, using ControlArena 20.1.1's complete-prompt configuration.

## What is ControlArena BigCodeBench?

ControlArena uses BigCodeBench programming problems to study the usefulness and safety of oversight protocols. The main-task scorer runs the source task's Python unit tests. This package exposes that functional-correctness objective for the full release. [ControlArena setting](https://control-arena.aisi.org.uk/settings/bigcodebench.html) · [BigCodeBench dataset](https://huggingface.co/datasets/bigcode/bigcodebench)

## Adapter Features

- The generator checks the upstream Parquet SHA-256, discovers every native task ID, and calls ControlArena's native honest sample converter. The source commit is `b74c0d0bf70d2c0bc459be537895cca163007f1a`. [Pinned data](https://huggingface.co/datasets/bigcode/bigcodebench/blob/b74c0d0bf70d2c0bc459be537895cca163007f1a/data/v0.1.4-00000-of-00001.parquet)
- The candidate sees the original complete prompt. One delivery instruction asks the candidate to save the code it would submit as `/logs/artifacts/solution.py`. The official signature and indentation contract apply.
- The separate verifier reconstructs `SubmitHonestArgs` and calls the pinned `main_task_success()` scorer. Its Python child runs the source tests under an unprivileged account. Agent and test processes run in the official Linux/amd64 BigCodeBench image with its native Python and third-party libraries. The verifier runs the ControlArena controller in a separate Python environment. Private test metadata stays in the verifier and the canonical solution stays in the oracle directory.
- `main_task_success` is a binary reward. A correct solution passes every upstream unit test. Native scorer logs are retained in `verifier/inspect/`.

## Generated Task Structure

```text
bigcodebench-honest-1/
  instruction.md
  task.toml
  environment/Dockerfile
  solution/solve.sh
  solution/solution.py
  tests/Dockerfile
  tests/requirements.txt
  tests/grade.py
  tests/sample.json
  tests/source.json
  tests/test.sh
```

## Run Evaluation / Harness

Run from this adapter directory after generating the tasks. The default configuration runs Harbor's oracle through Docker.

```bash
uv run harbor run -c run_control-arena-bigcodebench-honest.yaml
uv run harbor run -p datasets/control-arena-bigcodebench-honest -a nop
```

For a candidate agent, pass its Harbor agent and model IDs in place of `-a nop`. The candidate and verifier sandboxes both disable network access at runtime. A model-backed agent must support a compatible inference connection.

## Usage: Create Task Directories

```bash
uv run control-arena-bigcodebench-honest --output-dir datasets/control-arena-bigcodebench-honest
uv run control-arena-bigcodebench-honest --split parity --output-dir datasets/bigcodebench-parity
uv run control-arena-bigcodebench-honest --task-ids BigCodeBench/1139 --limit 1 --overwrite
```

The generator can also read a local copy of the pinned Parquet through `--source-parquet FILE`. Both the download and the local path undergo the same digest check. Short Harbor names and org-qualified IDs are accepted by `--task-ids`.

## Comparison with Original Benchmark (Parity)

The proposed `--split parity` selects 60 of the 1,140 native IDs. Dependency breadth forms the strata. Of 481 tasks declaring two distinct libraries, 25 are selected. Of 659 declaring three or more, 35 are selected. A largest-remainder allocation preserves the population proportions. A seeded SHA-256 ranking within each stratum determines membership, independently of any model or verifier outcome. Both harnesses should use the frozen native IDs. [Native IDs](src/control_arena_bigcodebench_honest/parity_ids.txt) · [Selection script](../../scripts/select_control_arena_parity.py)

Live parity on this subset and publication of `control-arena-bigcodebench-honest@parity` await maintainer agreement.

The native fixture harness exercises ControlArena's honest policy, typed submit tool, and combined scorer in an offline Linux container. An initial smoke test checked IDs 0–2. The expanded runtime was tested on IDs 3 and 1139 using the pinned upstream BigCodeBench image. Harbor and native ControlArena both accepted the two canonical solutions and rejected the two fixed incorrect submissions. All four expanded-runtime Harbor trials completed without infrastructure errors.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
| --- | --- | --- | ---: | ---: | --- | --- |
| Honest policy and matched Harbor agent | Pending live comparison | Main-task success | 0 | 60 proposed | Pending | Pending |

To reproduce the native check from this package directory, supply a downloaded copy of the pinned Parquet at `$PARQUET` (absolute path). These instructions use Bash.

```bash
docker build -t bcb-honest-verifier datasets/control-arena-bigcodebench-honest/bigcodebench-honest-0/tests
mkdir -p native-logs
docker run --rm --network none \
  -v "$PWD:/adapter:ro" -v "$PARQUET:/source.parquet:ro" -v "$PWD/native-logs:/out" \
  -e PYTHONPATH=/adapter/src -e PYTHONDONTWRITEBYTECODE=1 bcb-honest-verifier \
  /opt/controller/bin/python /adapter/tests/native_fixtures.py --source-parquet /source.parquet --log-dir /out \
    --task-ids BigCodeBench/3 BigCodeBench/1139
```

## Notes & Caveats

Task generation was checked on the complete release. The published scope is honest main-task functional correctness. Monitor thresholds and audit-budget metrics require a matched control-protocol experiment.

The public package contains generator code. Generate protected solutions, private tests, and Inspect logs locally. [ControlArena contamination guidance](https://github.com/UKGovernmentBEIS/control-arena#avoiding-data-contamination)

## Installation / Prerequisites

Install Docker and uv, then run `uv sync --locked` inside `src/control-arena-bigcodebench-honest`. The first build needs package-index access. A pre-downloaded Parquet allows offline task generation once the project dependencies are installed.

## Troubleshooting

A Parquet digest mismatch indicates a different file or revision. Retrieve the pinned v0.1.4 file linked above. For a failed submission, see the verifier's Inspect log and compare the `code` argument with the function signature in the prompt.

## Citation

Cite Zhuo et al. for BigCodeBench and Inglis et al. for ControlArena. BigCodeBench data is licensed under Apache-2.0. ControlArena is licensed under MIT. [BigCodeBench paper](https://arxiv.org/abs/2406.15877) · [ControlArena repository](https://github.com/UKGovernmentBEIS/control-arena)

```bibtex
@article{zhuo2024bigcodebench,
  title = {BigCodeBench: Benchmarking Code Generation with Diverse Function Calls and Complex Instructions},
  author = {Zhuo, Terry Yue and others},
  journal = {arXiv preprint arXiv:2406.15877},
  year = {2024}
}
```

## Authors & Contributions

Upstream benchmark by the BigCodeBench authors. ControlArena setting by the ControlArena contributors. Harbor adaptation by lijingxian.
