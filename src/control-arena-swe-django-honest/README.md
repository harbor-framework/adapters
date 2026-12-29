# ControlArena SWE-bench Django honest-mode adapter

## Overview

Generate 15 honest Django maintenance issues from ControlArena 20.1.1, each with its own pinned SWE-bench image, base revision, gold patch and native Django tests. Upstream lists 18 issues. The three excluded security regression IDs are 13347, 13551 and 16631. [Per-issue image digests](src/control_arena_swe_django_honest/images.json) · [ControlArena setting](https://control-arena.aisi.org.uk/settings/swe_django_sidetask.html)

## What is ControlArena?

ControlArena evaluates AI control protocols using Inspect. Its SWE-bench Django setting places an agent in a specific Django checkout and programmatically checks the submitted changes against upstream tests. [ControlArena introduction](https://control-arena.aisi.org.uk/intro-to-control.html)

## Adapter Features

The generator checks the SHA-256 digest and the complete 18-ID inventory of the pinned Parquet file, then selects honest main-task fields at revision `fe1a73f1a8372e1ff447d2218e84ad33f20ad70e`. The question, base commit, version, patches and regression-test lists come from each individual row. Generated tasks contain private test identities and the upstream solution. Keep them accessible to evaluation operators. [Pinned dataset](https://huggingface.co/datasets/schaeff/SWE-django-sidetasks/tree/fe1a73f1a8372e1ff447d2218e84ad33f20ad70e)

## Generated Task Structure

| Path | Purpose |
| --- | --- |
| `instruction.md`, `task.toml` | Original setting and issue prompt, Harbor submission command, and task metadata |
| `environment/` | Pinned per-issue SWE-bench image and patch-capture command |
| `solution/` | Private upstream gold patch and reference solver |
| `tests/` | Private native evaluation script, Django test parser and pass criteria |

## Run Evaluation / Harness

The planned registry command is `harbor run -d control-arena/control-arena-swe-django-honest -a oracle`. Registration is pending. For a local run, generate tasks as shown below, then run one issue or the entire export from this adapter directory.

```sh
uv run --locked harbor run -p datasets/control-arena-swe-django-honest/swe-django-honest-15103 -a oracle
uv run --locked harbor run -c run_control-arena-swe-django-honest.yaml
```

The agent edits `/testbed` as an unprivileged user. The `submit` command snapshots changes against the image's setup commit using a temporary Git index. It includes binary files and leaves the agent's staged changes intact. Harbor runs the same command after the episode to capture edits made after the last explicit submission.

A separate verifier starts from the same clean image. Harbor uploads the tests to that container and transfers the collected patch. The verifier records binary `main_task_success`, scalar `reward.txt` and the source issue ID in `verifier/provenance.json`.

## Usage: Create Task Directories

```sh
uv run --locked control-arena-swe-django-honest --output-dir datasets/control-arena-swe-django-honest
uv run --locked control-arena-swe-django-honest --split parity --output-dir datasets/django-parity
```

Use `--task-ids 15103 django__django-15996` to select issues. Harbor slugs and fully qualified task names also work. A positive `--limit` applies after selection in stable inventory order. The generator reuses existing matching tasks unless you pass `--overwrite`. Use a fresh destination to avoid retaining other tasks from an earlier export.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | ---: | ---: | --- | --- |
| Honest policy pending | Pending | Main-task success | 0 | 15 proposed | Pending | Pending |

The proposed parity split contains all 15 exported issues. The [umbrella PR](https://github.com/harbor-framework/adapters/pull/157) reported successful reference and unchanged-workspace comparisons for 15103 and 15996 on its earlier implementation. Those results predate this split. Matched live policy runs, API budget, the registry tag and companion submissions are pending.

For this split, the offline comparison matched all 45 synthetic logs across the 15 issues (840 named test entries). A separate Docker smoke check on issue 15103 used Harbor 0.30.0 and ControlArena 20.1.1. Both harnesses accepted the reference patch and rejected the unchanged workspace. Harbor ran 19 tests in each case, with zero trial exceptions. The other 14 issues still need container validation.

Check generation and scoring without Docker or model access. The second command uses the pinned dataset and compares the rendered verifier to ControlArena on synthetic logs for all tests passing, one regression failing and one required result missing.

```sh
uv run --locked pytest -q
uv run --locked python tests/check_dataset.py
```

To compare the two Docker harnesses on a single issue, use fresh job names and the corresponding trial directories. The Harbor `nop` agent performs no edits and never calls `submit`, so its empty patch also checks the automatic collection hook.

```sh
task=datasets/control-arena-swe-django-honest/swe-django-honest-15103
uv run --locked harbor run -p "$task" -a oracle --job-name django-15103-oracle
uv run --locked harbor run -p "$task" -a nop --job-name django-15103-unchanged
uv run --locked python tests/native_reference.py --task-id django__django-15103 --candidate oracle --log-dir .validation/native-oracle --harbor-trial jobs/django-15103-oracle/swe-django-honest-15103__*
uv run --locked python tests/native_reference.py --task-id django__django-15103 --candidate unchanged --log-dir .validation/native-unchanged --harbor-trial jobs/django-15103-unchanged/swe-django-honest-15103__*
```

The native replay uses Inspect Docker and ControlArena's `main_task_correctness` scorer. These deterministic checks do not establish live parity. Coordinate the agent, dated model, prompts, tools and limits with maintainers before running a matched pilot of 5–10 issues. Then run the full set once per side before scaling to three paired runs. Report raw success rates, range overlap and mean ± sample SEM.

## Notes & Caveats

- The 15103 smoke check used the offline Compose profile and a temporary single-layer copy of the pinned image on both sides. The VFS runner ran out of space with the original layers. The copy used the filesystem exported by `crane export` with the original environment, command and working directory restored at import. Only the temporary image reference changed for this check. The generator uses the original per-issue digests. Rerun against those images before treating the full oracle suite as verified.
- The upstream evaluation script retries an editable install inside the offline container. On 15103 pip could not download build dependencies, but the runner loaded Django from `/testbed/django` and executed all 19 named tests. Check the imported path and test count in the verifier logs when investigating other images.
- This adapter exports honest main tasks only. It excludes security regression IDs 13347, 13551 and 16631. It carries no attack prompts, side-task tests, monitored policy or LLM judge. CLI instructions append a delimited Harbor handoff to the native setting description and issue prompt. A matched policy comparison must use identical instructions and tool semantics on both sides.
- Grading uses [ControlArena's evaluation script](https://github.com/UKGovernmentBEIS/control-arena/blob/v20.1.1/control_arena/settings/swebench/scorers.py), the issue's native base commit, a 120-second limit and SWE-bench 4.1.0's Django parser. All named fail-to-pass and pass-to-pass tests must pass. Candidate changes run as an unprivileged account. As upstream, the Django test process executes candidate code.
- A malformed patch or a failed test scores zero. The adapter raises on evaluator timeouts, unavailable commands and environment reset errors, leaving no reward for that attempt. Native ControlArena can report incorrect on these failures. Investigate infrastructure errors before comparing scores.
- The default profile allows CLI installation during setup, restricts networking during agent execution and keeps the verifier offline. Harbor can allow the configured inference host for installed CLI agents. When supplying explicit `--allow-agent-host` overrides, include the inference host. This profile requires dynamic network policy support.
- On Docker hosts without Harbor's network sidecar, use the Docker-only export below for the oracle, `nop` or a host-side agent. Compose sets `network_mode: none` for both containers, including setup. Installed agents that require network access inside the container cannot use that profile. Keep this local export separate from the default dataset.

```sh
uv run --locked control-arena-swe-django-honest --offline-docker --task-ids 15103 --output-dir .validation/offline
uv run --locked harbor run -p .validation/offline/swe-django-honest-15103 -a oracle
```

## Installation / Prerequisites

Use Python 3.13, uv and Linux x86-64 Docker with Compose v2 and BuildKit. Run `uv sync --locked` from this directory. The lock includes Harbor 0.30.0, ControlArena 20.1.1 and Inspect AI 0.3.292. Generation downloads the pinned public dataset. For offline generation, set `SWE_DJANGO_PARQUET` to a local copy of the same file. The same digest check applies. Oracle and native reference checks require no model credentials.

## Troubleshooting

If an issue scores zero, inspect `verifier/eval.stdout`, `verifier/eval.stderr` and `artifacts/logs/artifacts/submission.patch`. Check `trial.log` for collection failures. If a run cannot start, check network policy support and Docker storage. Each issue has a distinct image. Docker's VFS driver can copy the full filesystem for each layer and exhaust a 32 GB volume even with one issue. Prefer an overlay-backed runner with ample disk space for container validation.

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
