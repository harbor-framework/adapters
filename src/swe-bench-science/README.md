# SWE-bench Science Adapter for Harbor

## Overview

SWE-bench Science evaluates how well coding agents repair scientific software at the repository level. It spans **20 scientific domains**, with **119 tasks** drawn from **98 GitHub repositories**. Each task starts from a fixed snapshot of a real scientific codebase and checks whether the repair preserves the expected scientific behavior. [SWE-bench Science paper](https://arxiv.org/pdf/2608.19799)

The Harbor adapter generates the benchmark's **96 default tasks**. The other 23 are license-gated. [Dataset](https://huggingface.co/datasets/OpenMOSS-Team/SWE-bench-Science)

## What is SWE-bench Science?

Agents repair scientific software in a released repository baseline. The upstream verifier applies their patches to a clean worktree, runs public and held-out tests, and returns a binary reward. [Benchmark](https://github.com/OpenMOSS/SWE-bench-Science)

## Adapter Features

- Uses the released prompts and two prebuilt Docker images per task, each pinned by digest.
- Runs the upstream Git diff collector after the agent exits and sends `model.patch` to the separate, offline verifier.
- Records the binary reward and keeps the original grader report as `upstream-reward.json`.

### Docker environments

The generated `environment/Dockerfile` has one instruction, `FROM <upstream task image>`. The image already contains the released repository baseline and its dependencies. Harbor uses the working directory from the task bundle's `task.toml`. This keeps the agent environment the same as the one used by Pier, the upstream runner.

The SWE-bench Verified adapter also starts from prebuilt task images. Its Dockerfile sets `/testbed` as the working directory, installs `uv`, and creates `/logs`. The Science adapter's build steps live in `tests/Dockerfile`. It starts from the separate upstream verifier image, copies and checksum-checks the task grader, and installs a Harbor wrapper that calls the upstream test script.

## Generated Task Structure

```text
task_NNN/
├── instruction.md
├── task.toml
├── environment/
│   └── Dockerfile       # prebuilt agent image
├── tests/
│   ├── Dockerfile       # prebuilt verifier image and grader setup
│   ├── grader-NNN.py
│   └── test.sh
└── solution/            # generated when a verified patch is supplied
    ├── oracle.patch
    └── solve.sh
```

Tasks may also include upstream material and fixture notices.

## Run Evaluation / Harness

Run the commands below from the adapters repository root. The registry release is pending. Use the local task directories generated under [Usage](#usage-create-task-directories).

### Run a dataset or individual trial

Set `AGENT` and `MODEL` for the agent you want to evaluate.

```sh
harbor run -p datasets/swe-bench-science -a "$AGENT" -m "$MODEL"
harbor trial start -p datasets/swe-bench-science/task_038 -a "$AGENT" -m "$MODEL"
```

For a hosted model, set `network_mode = "allowlist"` and `allowed_hosts` under `[agent]` in your local task configs. Allow setup hosts under `[environment]` if needed. Keep the verifier offline. [Upstream network policy](https://github.com/OpenMOSS/SWE-bench-Science/blob/main/docs/run-batch.md#offline-network-isolation)

### Run Oracle verification with the job config

**65 of 96 default tasks** have independently prepared patches that pass on both Pier and Harbor. The Harbor Oracle run scored **1.000 across 65 trials**, with zero exceptions. The repairs were prepared with help from Codex CLI `0.172.0` using `gpt-5.6-luna`.

Place the verified patches in `jobs/science-oracles/task_NNN/oracle.patch`. The reference YAML runs Harbor’s Oracle agent on the generated patch set.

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

## Usage: Create Task Directories

Download the default tasks and generate them from the adapters repository root.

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

Use `--task-ids` to select specific tasks.

## Comparison with Original Benchmark (Parity)

We selected six of the 65 Oracle-verified tasks to cover Python, C, C++, and all three upstream bundle layouts. Both runners used the upstream verifier.

| Agent | Model | Metric | Runs per side | Tasks | Pier (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| Codex CLI 0.172.0 | DeepSeek V4.1 Flash | Patch pass rate | 3 | 6 | 77.78% ± 5.56 pp | 77.78% ± 5.56 pp |

Run-score ranges overlap. Per-task pass-rate MSE was `0.0370`. [Raw scores and settings](parity_experiment.json) · [Original benchmark](https://github.com/OpenMOSS/SWE-bench-Science) · [Adapter PR](https://github.com/harbor-framework/adapters/pull/171)

From the adapter repo root, set `SCIENCE_REPO` to the upstream checkout. Use the same DeepSeek Responses URL (`CODEX_BASE_URL`), credentials (`OPENAI_API_KEY`), and Codex provider TOML (`CODEX_CONFIG`) on both sides. Disable web search and set the Harbor allowlists as described above. Use a Harbor build that supports the Codex provider config. [Pier setup](https://github.com/OpenMOSS/SWE-bench-Science/blob/main/docs/run-batch.md)

```sh
sample=datasets/swe-bench-science-parity
uv run --project src/swe-bench-science swe-bench-science \
  --source-dir ../swe-bench-science-upstream --split parity --output-dir "$sample"

pier_sample=datasets/swe-bench-science-pier-parity
mkdir -p "$pier_sample"
for task in "$sample"/task_*; do
  cp -R "../swe-bench-science-upstream/tasks/${task##*/}" "$pier_sample/"
done

MODEL=deepseek-flash CODEX_VERSION=0.172.0 CODEX_REASONING_EFFORT=high \
  python "$SCIENCE_REPO/scripts/run_batch.py" --path "$pier_sample" --agent codex \
  --agent-kwarg "config_toml_file=$CODEX_CONFIG" --n-concurrent 2

harbor run -p "$sample" -a codex -m deepseek-flash --n-concurrent 2 \
  --agent-kwarg version=0.172.0 --agent-kwarg reasoning_effort=high \
  --agent-kwarg "config=$CODEX_CONFIG"
```

Repeat the paired runs three times in total.

## Notes & Caveats

OpenMOSS withholds the reference patches. For BLAS or OpenMP resource limits, the generator accepts `--verifier-env`. Apply the same verifier settings on both runners for parity. [Upstream dataset contract](https://github.com/OpenMOSS/SWE-bench-Science/blob/main/docs/dataset-contract.md)

## Installation / Prerequisites

Use Python 3.12, `uv`, and Docker Engine 28+ on Linux amd64. Use a Harbor build that supports separate verifiers, post-agent artifact collection, and Docker network policies.

## Troubleshooting

Check the Docker image architecture and open `upstream-reward.json` for details on verifier failures.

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

Adapter scaffold by [jys-sun](https://github.com/jys-sun).
