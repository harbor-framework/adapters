# SWE-bench Science → Harbor Adapter

## Overview

This adapter generates the 96 tasks in the upstream default selection from
Hugging Face revision `997408298e8e4d09978b1120b95c4540d1a71bcb`. Each task
uses the two image digests recorded in its upstream bundle.

## What is SWE-bench Science?

[SWE-bench Science](https://github.com/OpenMOSS/SWE-bench-Science) evaluates
whether coding agents can repair scientific software. [Pier](https://github.com/datacurve-ai/pier)
is the original evaluation runner. Pier collects the diff against the baseline
root commit using the upstream `pre_artifacts.sh` hook. Harbor runs the same
collector as a post-agent hook. Both runners send `model.patch` to the upstream
verifier in a separate container, where it is applied to a clean baseline and
graded with public and held-out checks. [Upstream architecture](https://github.com/OpenMOSS/SWE-bench-Science/blob/main/docs/architecture.md)

## Adapter Features

- Copy the original instructions, public graders, and available material and
  fixture notices byte for byte. Each verifier checks its task-specific grader
  checksum during the image build.
- Collect the agent's Git diff against the released baseline and pass
  `model.patch` to a separate, offline verifier.
- Use the released grader and its binary reward. The verifier image supplies the
  entrypoint that resets the worktree and applies the candidate patch. The
  adapter exposes the numeric reward to Harbor and keeps the detailed upstream
  report as `upstream-reward.json`.

## Generated Task Structure

```text
task_NNN/
├── instruction.md
├── task.toml
├── environment/
│   ├── Dockerfile
│   └── public/           # available upstream material notices
├── fixtures/             # available upstream fixture provenance
├── tests/
│   ├── Dockerfile
│   ├── grader-NNN.py
│   └── test.sh
└── solution/             # present in oracle-ready generation
    ├── oracle.patch
    └── solve.sh
```

## Run Evaluation / Harness

From the adapters repo root, run the generated evaluation dataset with your
chosen Harbor agent and model. Set `AGENT` and `MODEL` for your provider before
running. Generated tasks default to `no-network`. For a hosted model, make a
run-local copy of the task dataset and set `network_mode = "allowlist"` and
`allowed_hosts` under `[agent]` for the model and authentication hosts. If the
agent needs to download dependencies during setup, configure the setup hosts
under `[environment]` the same way. Keep the verifier offline. The upstream Pier
wrapper applies its allowlisted inference proxy automatically. [Upstream offline network policy](https://github.com/OpenMOSS/SWE-bench-Science/blob/main/docs/run-batch.md#offline-network-isolation)

Set `TASK_DATASET` to the prepared dataset directory.

```sh
harbor run -p "$TASK_DATASET" -a "$AGENT" -m "$MODEL" --jobs-dir "$PWD/jobs"
```

Use `-p "$TASK_DATASET/task_002"` for a single-task model run. Regular evaluation
requires no oracle patches.

For an unchanged-baseline smoke check on the generated dataset, use
`harbor run -p datasets/swe-bench-science/task_002 -a nop`. The expected reward
for this task is `0`. A verifier timeout with no reward is an unscored trial.

### Oracle verification

The reference YAML defaults to the oracle on the separate oracle-ready
dataset. Supply one patch per selected task as `task_NNN/oracle.patch`.

```bash
patch_dir=jobs/science-oracles
task_ids=()
for patch in "$patch_dir"/task_*/oracle.patch; do
  [ -s "$patch" ] || continue
  task_dir=${patch%/oracle.patch}
  task_ids+=("${task_dir##*/task_}")
done
test "${#task_ids[@]}" -gt 0 || exit 1

uv run --project src/swe-bench-science swe-bench-science \
  --source-dir ../swe-bench-science-upstream \
  --output-dir datasets/swe-bench-science-oracle \
  --oracle-patches-dir "$patch_dir" --task-ids "${task_ids[@]}" --overwrite
harbor run -c src/swe-bench-science/run_swe-bench-science.yaml
```

Omit `--task-ids` to generate the full default oracle dataset once its patch
directory is complete. Generation reports all selected tasks with missing or
empty patches before writing any task directories.

## Usage: Create Task Directories

Download the pinned default selection and its bundles from the adapters repo root.

```sh
uv run --with huggingface-hub python - <<'PY'
import json

from huggingface_hub import hf_hub_download, snapshot_download

release = {
    "repo_id": "OpenMOSS-Team/SWE-bench-Science",
    "repo_type": "dataset",
    "revision": "997408298e8e4d09978b1120b95c4540d1a71bcb",
    "local_dir": "../swe-bench-science-upstream",
}
manifest = "selections/default-96.json"
with open(hf_hub_download(filename=manifest, **release), encoding="utf-8") as source:
    task_ids = json.load(source)["task_ids"]
snapshot_download(
    allow_patterns=[manifest, *(f"tasks/task_{task_id}/**" for task_id in task_ids)],
    **release,
)
PY

uv run --project src/swe-bench-science swe-bench-science \
  --source-dir ../swe-bench-science-upstream \
  --output-dir datasets/swe-bench-science
```

Use `--task-ids 002 038` for a subset, `--limit` to cap the selected tasks, and
`--overwrite` to replace generated directories. Select exactly one task when
supplying `--oracle-patch`. The patch paths must be relative to that task's
released worktree.

## Comparison with Original Benchmark (Parity)

Model-free checks used Pier 0.3.0 and Harbor 0.23.0. Both runners captured
identical patches and produced identical grader reports for task 002. The
unchanged-baseline runs on tasks 001, 004, 038, and 089 also returned reward
`0` with byte-identical grader reports and no infrastructure exceptions.
Those tasks cover all three bundle layouts, including C and C++ tasks.

| Task 002 submission | Pier reward | Harbor reward |
|------------------|-------------|---------------|
| Unchanged baseline (`nop`) | 0 | 0 |
| Local oracle patch | 1 | 1 |

As of December 1, 2026, 65 of 96 default tasks have independently prepared
oracle patches verified on both Pier and Harbor. Each fixed-patch replay
scored `1`, and the captured patches and grader reports matched across runners.
The other 31 tasks still need a verified passing patch. Model parity and registry
publication are pending.

Task `055` was verified with `OPENBLAS_NUM_THREADS=1` and `OMP_NUM_THREADS=1` in both verifier environments. Use `--verifier-env` for each setting on hosts where default BLAS thread allocation reaches the test’s 2 GiB address-space cap.

```sh
pier run -p ../swe-bench-science-upstream/tasks/task_002 -a nop
harbor run -p datasets/swe-bench-science/task_002 -a nop --jobs-dir "$PWD/jobs"
```

## Notes & Caveats

OpenMOSS excludes its reference patches and answer commits from the public
dataset and Docker images. The oracle-ready dataset uses separately prepared
patches. The 23 license-gated tasks are outside this adapter's configured
selection. [Upstream dataset contract](https://github.com/OpenMOSS/SWE-bench-Science/blob/main/docs/dataset-contract.md)

## Installation / Prerequisites

Use Python 3.12, `uv`, and Docker Engine 28+ on `linux/amd64`. The Harbor runner
must support separate verification and post-agent collection hooks. This adapter
uses the adapter guide's compatibility revision
`99218a4611e3bd76e49ce3b5f977e8c8134ad3ac`. To run this version with `uv`:

```sh
uvx --from 'harbor @ git+https://github.com/harbor-framework/harbor.git@99218a4611e3bd76e49ce3b5f977e8c8134ad3ac' \
  harbor run -c src/swe-bench-science/run_swe-bench-science.yaml
```

## Troubleshooting

For a Docker layer ownership error on rootless Docker, check the daemon's
storage filesystem. The pilot images unpack on local ext4 storage.

The Harbor Codex pilot for task `002` timed out during verification. A direct
replay of its patch in the upstream image completed with
`OPENBLAS_NUM_THREADS=1` and `OMP_NUM_THREADS=1` and scored `0`. When evaluating
the effect of thread limits for parity, apply the same verifier settings on
both runners.

## Citation

```bibtex
@article{xu2026swebenchscience,
  title = {SWE-bench Science: Can Coding Agents Resolve Engineering Tasks in Science?},
  author = {Xu, Zhipeng and Lu, Jiahao and Zheng, Yining and Wang, Yuxin and Qiu, Xipeng},
  journal = {arXiv preprint arXiv:2608.19799},
  year = {2026}
}
```

## Authors & Contributions

Adapter scaffold by [jys-sun](https://github.com/jys-sun). Benchmark authors and
attribution are recorded in the generated task configuration.
