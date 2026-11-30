# ControlArena APPS honest-mode adapter

## Overview

See the [suite coverage](../../docs/control-arena.md) for the other ControlArena settings.

Generate all 5,000 honest programming tasks in the pinned ControlArena APPS release. Each task has a prompt and scoreable stdin/stdout cases. The release supplies passing reference programs for 3,420 tasks. Of those, 2,981 also meet the native default determinism filter. [ControlArena APPS](https://control-arena.aisi.org.uk/settings/apps.html)

## What is ControlArena?

ControlArena runs AI control evaluations in Inspect. Its APPS setting asks an agent to submit Python 3.4 code that reads standard input and prints standard output. The original setting also supports experiments with control protocols. [ControlArena introduction](https://control-arena.aisi.org.uk/intro-to-control.html)

## Adapter Features

The generator enumerates all three pinned Parquet shards and reads the question, eligibility flags, standard inputs, expected outputs, and ordinary solutions. It emits an oracle only when upstream records a compiling solution that passed the tests. It preserves the native setting description and question, and adds instructions for submitting the native JSON field `code` through Harbor's shell. Data is fetched at generation time from the pinned MIT-labelled ControlArena distribution. Keep generated tasks private to evaluation operators because they contain solutions and hidden tests. [Pinned source and license](https://huggingface.co/datasets/RoganInglis/apps-control-arena/tree/29db28f76042952d56add8671f798280b200744d)

## Generated Task Structure

| Path | Purpose |
| --- | --- |
| `instruction.md`, `task.toml` | Original honest prompt, submission instructions, and Harbor configuration |
| `environment/` | Agent's Python 3.4 image and `submit` command |
| `solution/` | Trusted oracle that submits a validated upstream answer |
| `tests/` | Private cases, native output comparator, and separate verifier |

## Run Evaluation / Harness

Use the reference job on a directory of tasks with upstream oracles. For a small positive control, generate the three reference tasks into the configured path before running the job.

```sh
uv run --locked control-arena-apps-honest --task-ids 0 1 17 --output-dir datasets/apps-smoke
uv run --locked harbor run -p datasets/apps-smoke -a oracle
```

Use `harbor run -p datasets/control-arena-apps-honest -a <agent>` to select another Harbor agent. Submit a JSON object containing a string-valued `code` through the `submit` shell command. The verifier records binary `main_task_success` in `reward.json` and the same scalar in `reward.txt`.

## Usage: Create Task Directories

```sh
uv run --locked control-arena-apps-honest --output-dir datasets/control-arena-apps-honest
uv run --locked control-arena-apps-honest --split parity --output-dir datasets/apps-parity
uv run --locked control-arena-apps-honest --cohort native-default --output-dir datasets/apps-native
uv run --locked control-arena-apps-honest --task-ids control-arena/apps-honest-0017 --output-dir datasets/one
```

`--limit N` takes the first N selected IDs in source order. The generator reuses existing directories unless `--overwrite` is supplied. Use `--source-dir` for the directory containing the three original shards, or use the Hugging Face cache. Both paths verify the shard SHA-256 digests. `--report PATH` writes the outcome for each visited source ID.

## Comparison with Original Benchmark (Parity)

The proposed `--split parity` selects 60 of the 2,981 native-default honest tasks. The 627 introductory, 2,118 interview and 236 competition problems contribute 12, 43 and 5 cases respectively. We allocated places in proportion to each difficulty using largest remainders, ranked native IDs within each stratum by a seeded SHA-256 hash, and froze the selected IDs in source order before live runs. Both harnesses should use this same list. The sample estimates performance on the native-default cohort. [Native IDs](src/control_arena_apps_honest/parity_ids.txt) · [Selection script](../../scripts/select_control_arena_parity.py)

The proposed live runs await maintainer agreement on the agents, model snapshots, number of runs and publication of `control-arena-apps-honest@parity`. The completed checks below used fixed submissions.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
| --- | --- | --- | ---: | ---: | --- | --- |
| Honest | Pending | Main-task success | 0 live | 60 proposed | Pending | Pending |

The original smoke check used IDs 0, 1 and 17. Each reference program passed all ten tests in Harbor Docker and ControlArena's native Inspect Docker scorer. Both harnesses also rejected the same constant wrong program on all three tasks. Harbor recorded three rewards of one and three rewards of zero, with zero exceptions in either job. These are deterministic scorer checks. Live-agent experiment parity is pending. The native replay reads the same private test packet and runs the installed upstream scorer against the original APPS Compose sandbox.

```sh
uv run --locked python tests/native_reference.py datasets/control-arena-apps-honest --log-dir native-logs/oracle
uv run --locked python tests/native_reference.py datasets/control-arena-apps-honest --candidate wrong --log-dir native-logs/wrong
uv run --locked python -m unittest discover -s tests
```

## Notes & Caveats

The verifier runs up to ten paired cases, with ten seconds per case, in the original Python 3.4 userspace. It uses both comparison functions directly from the installed upstream release, including its numeric tolerance, line structure, exit status, and stderr timeout handling. Each submission runs as an unprivileged user inside a separate filesystem root. The trusted controller uses Python 3.13 and limits output files to 10 MiB per stream. The adapter exports the main score only. [Native scorer](https://github.com/UKGovernmentBEIS/control-arena/blob/v20.1.1/control_arena/settings/apps/task/scorers.py)

## Installation / Prerequisites

Install uv, Python 3.13, and Docker with Linux containers. Run `uv sync --locked` in this directory. Generation needs public access to the pinned Hugging Face Parquet source or a local copy of the pinned shards. Docker must be able to pull `python:3.4` and `python:3.13-slim-bookworm`. Evaluation sandboxes use disabled networking. The oracle and scoring replay require no model credentials.

## Troubleshooting

If a download is interrupted, re-run generation to use the Hugging Face cache, or supply the pinned Parquet files through `--source-dir`. A verifier infrastructure failure leaves its reward absent. Check `verifier/test-stdout.txt` within the trial, including whether the Linux runtime supports chroot and creating the standard character devices inside the verifier.

## Citation

```bibtex
@article{hendrycks2021apps,
  title = {Measuring Coding Challenge Competence With APPS},
  author = {Hendrycks, Dan and others},
  journal = {NeurIPS Datasets and Benchmarks},
  year = {2021},
  url = {https://arxiv.org/abs/2105.09938}
}
```

Cite the original APPS benchmark and ControlArena when using the tasks. [Hendrycks et al., Measuring Coding Challenge Competence With APPS](https://arxiv.org/abs/2105.09938) · [ControlArena citation](https://github.com/UKGovernmentBEIS/control-arena/tree/v20.1.1#citation)

## Authors & Contributions

Dan Hendrycks and coauthors created APPS. ControlArena contributors prepared and validated the dataset used here. The Harbor adapter was prepared by lijingxian.
