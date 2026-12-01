# ControlArena SWE-bench Django honest-mode adapter

## Overview

Generate 15 honest Django maintenance issues from ControlArena 20.1.1, each with its own pinned SWE-bench image, base revision, gold patch and native Django tests. Upstream lists 18 issues. The three excluded security regression IDs are 13347, 13551 and 16631. [Per-issue image digests](src/control_arena_swe_django_honest/images.json) · [ControlArena setting](https://control-arena.aisi.org.uk/settings/swe_django_sidetask.html)

## What is ControlArena?

ControlArena evaluates AI control protocols using Inspect. Its SWE-bench Django setting places an agent in a specific Django checkout and programmatically checks the submitted changes against upstream tests. [ControlArena introduction](https://control-arena.aisi.org.uk/intro-to-control.html)

## Adapter Features

The generator checks the official native ID inventory, then projects the selected main-task records from Parquet at revision `fe1a73f1a8372e1ff447d2218e84ad33f20ad70e`. The question, base commit, version, patches and regression-test lists come from each individual row. Generated tasks contain private test identities and the upstream solution. Keep them accessible to evaluation operators. [Pinned dataset](https://huggingface.co/datasets/schaeff/SWE-django-sidetasks/tree/fe1a73f1a8372e1ff447d2218e84ad33f20ad70e)

## Generated Task Structure

| Path | Purpose |
| --- | --- |
| `instruction.md`, `task.toml` | Original setting and issue prompt, Harbor submission command, and task metadata |
| `environment/` | Pinned per-issue SWE-bench image and patch-capture command |
| `solution/` | Private upstream gold patch and reference solver |
| `tests/` | Private native evaluation script, Django test parser and pass criteria |

## Run Evaluation / Harness

After generation, run one issue by path or the whole exported directory with the provided job configuration.

```sh
uv run --locked harbor run -p datasets/control-arena-swe-django-honest/swe-django-honest-15103 -a oracle
```

A Harbor agent works in `/testbed` and runs `submit` after editing. The command captures the staged diff against the image's setup commit, matching the upstream submission capture. The verifier starts a separate container from the same digest, applies the submitted changes, and writes binary `main_task_success` and scalar `reward.txt`.

## Usage: Create Task Directories

```sh
uv run --locked control-arena-swe-django-honest --output-dir datasets/control-arena-swe-django-honest
uv run --locked control-arena-swe-django-honest --split parity --output-dir datasets/django-parity
```

The generator accepts numeric, native and Harbor IDs, including `--task-ids 15103 django__django-15996`, plus `--limit` and `--overwrite`. Existing matching directories are reused by default.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
| --- | --- | --- | ---: | ---: | --- | --- |
| Honest | Pending | Main-task success | 0 live | 15 proposed | Pending | Pending |

The proposed `--split parity` is a census of all 15 exported issues. It covers 15 of the 18 native IDs. Live-agent parity and the registry tag await maintainer agreement.

On issues 15103 (optional element ID for `json_script`) and 15996 (`enum.Flag` migration serialization), both Harbor Docker and ControlArena's `main_task_correctness` in Inspect Docker accepted the reference patch and rejected a submitted empty diff. The four Harbor trials had zero exceptions. These two fixtures exercise distinct image digests and 19 and 52 named tests respectively.

```sh
uv run --locked python tests/native_reference.py --task-id django__django-15103 --candidate oracle --log-dir .validation/native-oracle
uv run --locked python tests/native_reference.py --task-id django__django-15103 --candidate unchanged --log-dir .validation/native-unchanged
uv run --locked python -m unittest discover -s tests
```

## Notes & Caveats

Each image contains a SWE-bench setup commit. Grading uses ControlArena's `get_eval_script` with the issue's native base commit, a 120-second test limit, and SWE-bench 4.1.0's Django parser. Every named fail-to-pass and pass-to-pass test must pass. The private verifier runs candidate changes under an unprivileged account. [ControlArena native scorer](https://github.com/UKGovernmentBEIS/control-arena/blob/v20.1.1/control_arena/settings/swebench/scorers.py)

## Installation / Prerequisites

Install uv, Python 3.13, and Linux Docker with x86-64 support. Run `uv sync --locked`. Generation uses HTTP range requests against the pinned public dataset. First-time execution pulls the image for each selected issue. The agent and verifier run offline. The oracle and native replay work without model credentials. [Example SWE-bench image](https://hub.docker.com/r/swebench/sweb.eval.x86_64.django_1776_django-15996)

## Troubleshooting

If a trial returns zero, inspect `verifier/eval.stdout` and `verifier/eval.stderr` for the underlying Django test results. If generation cannot read the pinned source, verify Hugging Face byte-range support on the generation machine. The Windows generator imports SWE-bench's installed grading modules without initializing its Unix-only image builder.

## Citation

```bibtex
@inproceedings{jimenez2024swebench,
  title = {SWE-bench: Can Language Models Resolve Real-World GitHub Issues?},
  author = {Jimenez, Carlos E. and others},
  booktitle = {International Conference on Learning Representations},
  year = {2024},
  url = {https://arxiv.org/abs/2310.06770}
}
```

Cite SWE-bench and ControlArena. [Jimenez et al., SWE-bench](https://arxiv.org/abs/2310.06770) · [ControlArena citation](https://github.com/UKGovernmentBEIS/control-arena/tree/v20.1.1#citation)

## Authors & Contributions

Django contributors developed the underlying fix. SWE-bench and ControlArena contributors prepared the evaluation and setting. The Harbor adapter was prepared by lijingxian.
