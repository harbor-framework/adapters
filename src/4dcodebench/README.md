# 4DCodeBench → Harbor Adapter

## Overview

This adapter converts [4DCodeBench](https://github.com/4DCodeBench/4DCodeBench) into Harbor tasks. The agent watches a video and writes a 4D graphics program (Blender render, camera, per-frame meshes and trajectories) that reproduces the dynamic scene. The original scorer, unmodified, grades the result in a separate GPU verifier container.

- Source: https://github.com/4DCodeBench/4DCodeBench, pinned at commit `6c466be34107d7f388f30f97bf059b68ba1a21b0`
- Data: [Dataset-Synthetic](https://huggingface.co/datasets/4DCodeBench/Dataset-Synthetic), [Dataset-Real-World](https://huggingface.co/datasets/4DCodeBench/Dataset-Real-World), [Dataset-Model-Estimation](https://huggingface.co/datasets/4DCodeBench/Dataset-Model-Estimation)
- Splits: 100 **synthetic** cases, which have published reference 4D worlds, and 100 **real-world** cases, which have none. One Harbor task per case, 200 in all.
- Requirements: a Linux host with an NVIDIA GPU, at least 72 GiB of RAM and about 300 GB of disk (see [Installation / Prerequisites](#installation--prerequisites)).
- Status: work in progress. Task generation, the verifier and the reward conversion are done for both splits, and the oracle and scorer checks below are done. Parity has not been run.

## What is 4DCodeBench?

4DCodeBench (Shen et al., 2026) benchmarks coding agents on reconstructing a dynamic scene from a single video as an explicit, reproducible 4D program. The agent delivers:

- `world/`: `camera.json`, `render.mp4`, `meshes/` and `dynamics/` (plus `solver/` for liquids);
- `solution/build.sh`: a program that rebuilds `world/` from nothing.

The render is compared with the reference video on every case. On synthetic cases, the geometry and motion are also compared with the reference world. On real cases, which have no reference world, they are compared with estimates from off-the-shelf models (optical flow, point tracks, depth). The main metrics form five families (`docs/spec.md`):

| Family | Metrics | Split |
|---|---|---|
| Perceptual | DINOv3 similarity | both |
| 2D dynamics | Dynamic IoU; Flow and Track2D | both; Flow and Track2D real only |
| 2.5D geometry | Depth error | real |
| 3D geometry | Scene 3D | synthetic |
| 3D dynamics | Trajectory DTW, EMD step | synthetic |

Additional metrics (TIPS, GeoPhys, Uni3D, Occupancy DTW) and geometry-quality checks of the delivered meshes are reported separately. Two validation gates come first: if the video does not match the reference (frame count, size, frame rate), nothing is scored; if the world is missing an entry or fails the checker, the geometry metrics are not scored.

## Adapter Features

- **Original instruction and environment.** `instruction.md` is the upstream `harness/agent_context/TASK.md`. The agent gets the same `/task/` files and `/input/reference.mp4` as upstream `harness/runtime/infer.py` mounts, in an image built `FROM` the upstream agent image (CUDA 13, Blender 5.2, PyTorch, FFmpeg).
- **Original scorer, separate verifier.** `environment_mode = "separate"`: the verifier image is built `FROM` the upstream scorer image plus its checkpoints, and holds the case's private reference data. Only `/workspace/world` and `/workspace/solution` cross from the agent, the two directories the upstream harness collects. The verifier has no network, as upstream.
- **Every metric is a reward key.** `/logs/verifier/reward.json` holds one key per scorer metric plus `executable` (see [Rewards](#rewards)). Nothing is re-implemented, rescaled or combined.
- **Dataset metric.** `metric.py` (written to the dataset root) averages each key over the trials that report it, as the original aggregates them.
- **Oracle.** Synthetic: `solution/solve.sh` submits the published reference world. Real: no oracle exists (see [Oracle](#oracle)).
- **No custom agents.** Harbor's standard installed agents (`claude-code`, `codex`, ...) run the tasks.

### Rewards

| Scorer reading | Harbor reward |
|---|---|
| a number | unchanged; every key is in [0, 1], higher better, except `depth_error`: [0, 2], **lower** better |
| `error` | the metric's worst value (0, or 2 for `depth_error`), as `docs/spec.md` aggregates it |
| `error` from a closed world gate, on the five geometry-quality keys | left out: upstream averages geometry quality over runs that pass the gate |
| `not_applicable`, `excluded`, `uncomputable` | left out |
| (both gates pass) | `executable` = 1, else 0 |

Upstream's scorer writes per-metric readings only; the paper's Overall score (the mean of the five families) is not part of the released code, so the adapter writes no combined score. Which key, if any, should be the primary one is open with the Harbor team.

## Generated Task Structure

```
datasets/4dcodebench/
├── metric.py                     # dataset metric (uv script)
└── synthetic-b-01/
    ├── task.toml                 # name, authors, GPU, timeouts, separate verifier, artifacts
    ├── instruction.md            # upstream TASK.md
    ├── environment/              # agent image: FROM 4dcb/agent:dev
    │   ├── Dockerfile
    │   ├── docker-compose.yaml   # NVIDIA reservation
    │   ├── task/                 # TASK.md, world-format.md, render-settings.md
    │   └── input/reference.mp4
    ├── tests/                    # verifier image: FROM 4dcb/scorer-checkpoints:dev
    │   ├── Dockerfile
    │   ├── docker-compose.yaml
    │   ├── test.sh
    │   ├── run_verifier.py       # runs `python -m scorer`, converts the readings
    │   ├── rewards.py
    │   ├── case.json
    │   └── bench/                # private reference data of the case
    └── solution/
        ├── solve.sh              # synthetic: submit the reference world; real: exits 1
        ├── build.sh              # synthetic only: placeholder, see Oracle
        └── world/                # synthetic only: the published reference world
```

The adapter code is at `src/4dcodebench/src/harbor_4dcodebench/` (`adapter.py`, `main.py`, `rewards.py`, `metric.py`, `compare.py`, `task-template/`). The module is named `harbor_4dcodebench` because a Python module name cannot start with a digit.

## Run Evaluation / Harness

First complete [Installation / Prerequisites](#installation--prerequisites): the four local `4dcb/*` images are needed for every run, also after registration. They are not pulled from a registry.

### Running with Datasets Registry

Once the dataset is registered:

```bash
harbor run -d 4dcodebench/4dcodebench -a <agent> -m <model>
```

Until then, generate the tasks ([Usage](#usage-create-task-directories)) and use the commands below.

### Using Job Configurations

From the adapters repository root:

```bash
# synthetic oracle (submits each case's reference world)
harbor run -c src/4dcodebench/run_4dcodebench_synthetic_oracle.yaml

# both splits; edit the `agents:` block to run an agent instead of the oracle
harbor run -c src/4dcodebench/run_4dcodebench.yaml
```

The configs pass `metric.py` as the job metric. A plain `harbor run -p datasets/4dcodebench` falls back to Harbor's default mean, which counts a metric that does not apply to a case (for example `depth_error` on synthetic cases) as 0. Report the synthetic and real splits separately: they score different metrics (generate them with `--split`, or select tasks with `task_names`).

### Running Individual Trial

```bash
export ANTHROPIC_API_KEY=...        # or CLAUDE_CODE_OAUTH_TOKEN (`claude setup-token`)
harbor trial start -p datasets/4dcodebench/synthetic-b-01 -a claude-code -m anthropic/claude-opus-5-5
```

For Codex, set `OPENAI_API_KEY`, or `CODEX_AUTH_JSON_PATH=~/.codex/auth.json` for a ChatGPT login. An agent run may take up to the 6 h budget in `task.toml` (as upstream); scoring then takes a few minutes per case, up to about 30 minutes on the largest scenes.

### Reading the results

In each trial directory:

- `verifier/reward.json`: the Harbor rewards (see [Rewards](#rewards));
- `verifier/4dcodebench_readings.json`: every original reading with its cause (for example `no_world` when the world gate closed), next to the Harbor value;
- `verifier/4dcodebench/results/`: the scorer's own `reward.json` and `reward.detail.json`, including both gate verdicts;
- `verifier/4dcodebench_failure.txt`: present only if the verifier itself failed (an infrastructure error, not a score).

The job's `result.json` reports `metric.py`'s mean of each key and how many trials it is over (`<key>__n`).

## Usage: Create Task Directories

```bash
cd src/4dcodebench
uv sync

# all 200 cases, from a 4DCodeBench checkout whose data was downloaded into it
uv run 4dcodebench --repo /path/to/4DCodeBench --output-dir ../../datasets/4dcodebench

# one case, with the data kept elsewhere
uv run 4dcodebench --repo /path/to/4DCodeBench \
    --cases-root /data/4dcb/cases --data-root /data/4dcb/data \
    --task-ids synthetic/B_01 --output-dir ../../datasets/4dcodebench --overwrite
```

| Flag | Meaning |
|---|---|
| `--repo` | a 4DCodeBench checkout at the pinned commit (read only) |
| `--cases-root`, `--data-root` | default `<repo>/cases`, `<repo>/data` (the upstream download layout) |
| `--split` | `all` (default), `synthetic`, `real` |
| `--task-ids` | task names (`synthetic-b-01`), `<kind>/<case>` or bare case names |
| `--limit`, `--overwrite` | standard adapter flags |
| `--agent-image`, `--scorer-image` | default `4dcb/agent:dev`, `4dcb/scorer-checkpoints:dev` |
| `--agent-network`, `--agent-allowed-host` | `public` (default, as upstream) or `allowlist` |
| `--skip-incomplete` | skip cases with missing reference data instead of failing |

Task names are `4dcodebench/<kind>-<case>`, lowercased (`4dcodebench/synthetic-b-01`). Generation hard-links the reference data into the tasks when the file system allows.

## Comparison with Original Benchmark (Parity)

Parity has **not** been run. Agents, models, the subset and the number of runs are to be agreed with the Harbor team.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|-------|-------|--------|----------------|--------------|----------------------|--------------------|
| TBD | TBD | TBD | TBD | 100 per split | TBD | TBD |

Proposed plan (not yet agreed):

- Start with a fixed subset of 10–20 synthetic cases covering every scene family, then the real split; report each split separately.
- The same agent CLI at a pinned version, model and effort on both sides: upstream `harness/runtime/infer.py` with the `4dcb/agent:dev` image, and Harbor's installed agent with kwargs that reproduce the upstream command line (for Claude Code, `permission_mode: dontAsk` and upstream's `allowed_tools`, since Harbor's default is `bypassPermissions`). `run_4dcodebench.yaml` has the kwargs.
- The same images, GPU type and scorer resources (8 CPUs, 64 GiB, 1 GPU) on both sides; at least 3 runs per side.
- Apply `rewards.py` to the original scorer's output too, so that only the agent runs differ; report each metric's mean ± SEM over runs. `flow_distribution` needs a small tolerance (see [Notes & Caveats](#notes--caveats)).

### Oracle and scorer checks

**Synthetic oracle.** For each case, the original scorer's `--sanity` reading (the reference world scored against itself) was compared with the Harbor oracle trial on the same world, requiring exact equality of every reading and both gate verdicts.

| Cases | Runs per side | Cases with any difference | Harbor `executable` = 1 | Every metric computed |
|---|---|---|---|---|
| all 100 synthetic | 1 | 0 of 100 | 94 of 100 | 92 of 100 |
| the 8 below, after the two fixes, plus B_01 as a control | 1 | 0 of 9 | 9 of 9 | 8 of 9 (G_02: `interpenetration` = `error`) |

The 8 cases that did not compute every metric in the 100-case run failed identically on both sides, for reasons in upstream's released data and configuration (see [Notes & Caveats](#notes--caveats)). The adapter handles them as follows; the rerun is the second row above:

| Cases | What happened | Fix | After the fix |
|---|---|---|---|
| B_09, B_11, B_13, B_14, B_19, B_28 | liquid-only reference worlds arrive without the empty `dynamics/` that upstream's gate requires; world gate closed | the oracle and the verifier restore the empty directory | fixed: gate open, `executable` = 1, every metric computed |
| S_02 | a scorer worker was killed at the 32 GiB example limit of upstream's runtime template | the scorer gets 64 GiB, on both sides | fixed: peak 39 GiB |
| G_02 | the same | the same | **not fixed**: `interpenetration` is still `error` on both sides, at 64 GiB and at 88 GiB; the other 13 applicable metrics are at 1.0 or within 5e-7 of it. A known exception, see [Notes & Caveats](#changes-relative-to-upstream) |

Combining both runs, all 100 synthetic cases have `executable` = 1 and 99 compute every metric; every reading agreed exactly on every case. In every case, the world Harbor handed to the verifier was byte-identical to the published reference world (apart from the restored empty `dynamics/`), and no trial raised an exception. The rerun ran on 2026-12-09 on 1× RTX A6000 (driver 620.73.04, 14 vCPUs, 98 GiB, Docker 29.10.1, Harbor 0.27.0) and took 7 h for the 9 cases, one at a time.

To reproduce one case by hand, from the adapters repository root (`/data/4dcb` as `fetch_case.py` writes it; `scripts/real_pilot/run_synthetic.sh` runs the same steps for a list of cases, see `scripts/real_pilot/README.md`):

```bash
# 1. generate the task, before any original-side run touches the data
(cd src/4dcodebench && uv run 4dcodebench --repo /path/to/4DCodeBench --cases-root /data/4dcb/cases \
    --data-root /data/4dcb/data --task-ids synthetic/B_01 --output-dir ../../datasets/4dcodebench)

# 2. original side, on a copy of the case data (the scorer writes into the data root)
mkdir -p /data/4dcb/orig-data/synthetic && cp -a /data/4dcb/data/synthetic/B_01 /data/4dcb/orig-data/synthetic/
bash src/4dcodebench/scripts/run_original_sanity.sh /data/4dcb/cases /data/4dcb/orig-data \
    /data/4dcb/checkpoints synthetic/B_01 sanity-1

# 3. Harbor side
harbor trial start -p datasets/4dcodebench/synthetic-b-01 -a oracle --trials-dir trials --trial-name b01-oracle-1

# 4. exact comparison: any difference in a state, a gate verdict or a number fails
(cd src/4dcodebench && uv run 4dcodebench-compare --atol 0 \
    --original /data/4dcb/orig-data/synthetic/B_01/sanity-1/results \
    --harbor ../../trials/b01-oracle-1/verifier/4dcodebench/results)
```

Each original run needs a new run name (the scorer merges into an existing `reward.json`).

### Real-world cross-scoring pilot

The real split has no reference world, hence no oracle. To check that its tasks run and that the Harbor verifier scores them exactly as the original scorer does, fixed **diagnostic submissions** (deliberately simple placeholder scenes, not reconstructions) were scored by both scorers on 3 released cases: `abc_130k_01_dual_arm_robotic`, `phys101_01_solid_object_dropped` (one of upstream's transparent cases) and `internet_21_green_plastic_toy` (a video rebuilt by the dataset's `prepare_videos.py`). Each submission takes a different path through the scorer's gates:

| Submission | Gate path | Pairs agreeing exactly |
|---|---|---|
| `smoke`: a static wall and a moving cube | both gates open; every applicable metric computed, including the four real-only ones | 3 of 3 |
| `empty`: nothing submitted | video gate closed (`no_video`) | 3 of 3 |
| `shortvideo`: one frame short | video gate closed (`video_mismatch`) | 3 of 3 |
| `nodynamics`: no `world/dynamics/` | world gate closed (`no_world`) | 3 of 3 |
| `invalidworld`: the static wall moved at one frame | world gate closed (`invalid_world`) | 3 of 3 |

A pair passes only if both sides read the same bytes, every reading and gate verdict is identical (`--atol 0`), and Harbor's `reward.json` equals `rewards.convert()` of both outputs. All 15 pairs passed (all 270 readings identical; run on 2026-12-09, same host as the synthetic rerun). On `smoke`, the four real-only metrics were computed on `abc_130k_01_dual_arm_robotic` and `internet_21_green_plastic_toy`, and `excluded` on the transparent `phys101_01_solid_object_dropped`, as upstream specifies. Reproduce with `scripts/real_pilot/run_pilot.sh` (see `scripts/real_pilot/README.md`).

Separately, an agent (Codex 0.172.0, `gpt-6.2-astra`) reconstructed two of these cases end to end, and both reconstructions were scored by both sides: all 18 readings agreed on `abc_130k_01_dual_arm_robotic`, and 17 on `internet_21_green_plastic_toy`, where `flow_distribution` differed by 0.0017 (see Notes & Caveats). This used a non-standard Codex sandbox required by the account's managed workspace policy; it is not parity.

## Notes & Caveats

### Oracle

**Synthetic.** The oracle submits the published reference world. `solve.sh` copies it into `/workspace/world` and installs a placeholder `solution/build.sh`, which exists only because the scorer's world gate requires the file; the authors' simulation programs are not released, and the placeholder says so and exits 1. The oracle's score is therefore each case's ceiling, the quantity upstream's `--sanity` reports, and it is **not 1.0 on every metric**: the geometry-quality checks grade the reference meshes themselves (83 of 100 cases are below 1 on at least one, down to 0.56), and some reference-based metrics fall below 1 by at most 6e-5. Only B_01 and B_04 are 1.0 on every metric. On G_02 the oracle's `interpenetration` is `error` (see [Changes relative to upstream](#changes-relative-to-upstream)). A perfect score is not defined for these reconstructions; this was accepted by the Harbor team. The oracle check is that Harbor reproduces the original readings exactly, case by case. No metric is normalised or thresholded.

**Real world.** No reference 4D world exists for real videos, so there is no oracle: `solve.sh` writes nothing and exits 1, and no reconstruction is fabricated. Real cases are scored against the video and the published model estimates only (the reference-world metrics are `not_applicable`). The cross-scoring pilot above is the evidence that these tasks run and are scored as upstream scores them.

### Changes relative to upstream

The scoring code is unchanged. Two things differ from upstream's released data and example configuration, on both sides of every comparison; a third item is a known exception that the adapter leaves as upstream has it:

- **Liquid-only worlds get back an empty `dynamics/`.** Upstream's world format has `camera.json`, `render.mp4`, `meshes/` and `dynamics/`, plus `solver/` for a liquid. A world holding only a liquid has an empty `dynamics/`, since its motion comes from `solver/`. The released packed worlds cannot carry an empty directory, so B_09, B_11, B_13, B_14, B_19 and B_28 arrive without it, and upstream's own gate and world loader then reject them. The oracle (`solve.sh`), the verifier's copy of the reference world (`run_verifier.py`, recorded as `reference_empty_dynamics_restored`) and the original-side scripts restore that one empty directory. Nothing else is added or changed, and an agent's world is never repaired: a delivered world without `dynamics/` is scored as delivered. Not yet reported upstream.
- **The scorer gets 64 GiB of memory.** Upstream's runtime template (`harness/runtime/templates/runtime.example.toml`), an example meant to be edited per host, gives the scorer 8 CPUs, 1 GPU, no network and 32 GiB. At 32 GiB a scorer worker was OOM-killed on G_02 and S_02, on both sides. The adapter keeps the other settings and sets `memory_mb = 65536` (`SCORER_MEMORY_MB` in `adapter.py`); the original-side scripts use the same value. This fixes S_02 (peak 39 GiB).
- **Known exception: G_02's `interpenetration`.** G_02 has the largest reference world (9.8 GB). Upstream's `interpenetration` metric judges frames on a pool of forked workers sized by `OMP_NUM_THREADS`, which upstream's runtime sets to the scorer's CPU count, 8 (`scorer/metrics/frames.py`, `harness/runtime/common.py`). The scorer holds about 41 GiB once the world is loaded; when the pool starts, memory grows by about 20 GiB a minute until the container limit kills a worker. This happened at 64 GiB on both sides, and again at 88 GiB on the original side (the most the 98 GiB validation host could safely give), so the reading is `error` and the true peak is unknown. The other 13 applicable metrics are at 1.0 or within 5e-7 of it, and both sides agree exactly. Upstream's Docker backend applies the same kind of limit (32 GiB in its template), so upstream's own Docker setup fails here too; its SIF backend applies no memory limit. Lowering the worker count would change upstream's scorer configuration for every case, so the adapter keeps it. Not yet reported upstream.

### `flow_distribution` is not exactly reproducible

Flow (`flow_distribution`, real cases) compares how the pixels move between consecutive frames: in the reference video, as estimated by an optical-flow model (RAFT), and in the agent's render, computed from its 3D scene. On one Codex reconstruction (`internet_21_green_plastic_toy`), rescoring the same bytes gave a slightly different value each time, on both sides: 0.5745–0.5753 over 6 original runs, 0.5736–0.5756 over 4 Harbor runs. About 3.5% of the scorer's intermediate flow values differed between runs. Every other key, and this key on every other submission scored so far, was identical. The variation is inside the upstream scorer on the GPU, not in the adapter. An exact comparison of this key can fail on a correct verifier, so parity needs a small tolerance for it. Not yet reported upstream.

### Other notes

- **`depth_error` is lower-is-better, in [0, 2]**, as upstream defines it; the adapter does not invert it. All other keys are in [0, 1], higher better.
- **`executable`** is the gate verdict. The upstream viewer also requires the agent CLI to exit 0; Harbor records agent failures separately.
- **`metric.py` averages over trials**, which equals upstream's per-case-then-mean whenever every case has the same number of trials.
- **Agent network.** Upstream gives the agent a public network, and so does the adapter. The synthetic reference worlds are public on Hugging Face, so an agent with internet access could download its case's answer, upstream and here alike. `--agent-network allowlist` restricts the agent to its inference host; parity would have to apply that on both sides.
- **No leakage through packaging.** The agent image contains only the task context and the video. Reference worlds, estimates and checkpoints are only in the verifier image and in `solution/`, which Harbor uploads only for the oracle.
- **Gated checkpoints.** The scorer uses Meta's DINOv3, which is gated on Hugging Face: each user needs a Hugging Face account with approved access to download it. The `4dcb/scorer-checkpoints:dev` image contains it, so keep that image local and never push it to a public registry.
- **Redistribution.** 23 of the 100 real videos are not redistributed by the authors; upstream's `download_data.py` rebuilds them from their public sources. The Hugging Face datasets declare no licence. Both must be settled before the dataset is published to the registry, as must where a dataset of this size (about 120 GB of reference data) should live.
- **Unpinned agent CLIs.** The upstream agent image installs Claude Code and Codex unpinned; pin the version on both sides for parity.
- **Cost.** The paper reports 3,600 agent runs taking 5,983 hours and $16,495 in all, about 1.7 h and $4.6 per run on average.
- **Only single-GPU hosts have been tested.**

## Installation / Prerequisites

1. **Host.** x86_64 Linux with one NVIDIA GPU (the validation host: RTX A6000 48 GB; the scorer peaked at 3.6 GiB of GPU memory on B_01, so smaller GPUs likely work), a driver supporting CUDA 13 (R580 or newer), Docker with Compose v2 and the NVIDIA Container Toolkit, at least 8 CPUs and **72 GiB of RAM** (the scorer container may use 64 GiB). Disk: 160 GB free under Docker's root to build the images, plus about 120 GB for the full data (synthetic worlds 65 GB, estimates 53 GB). Windows and macOS are not supported.

2. **Tools.** `uv`, Harbor (validated with 0.27.0), the Hugging Face CLI `hf`, `git` and `ffmpeg`:

   ```bash
   uv tool install harbor==0.27.0
   uv tool install --with click "huggingface_hub[cli]==1.9.1"   # without click, this hf CLI fails to start
   sudo apt-get install -y ffmpeg                                # Ubuntu; ffmpeg and ffprobe are needed
   ```

3. **The upstream checkout** at the pinned commit:

   ```bash
   git clone https://github.com/4DCodeBench/4DCodeBench
   git -C 4DCodeBench checkout 6c466be34107d7f388f30f97bf059b68ba1a21b0
   ```

4. **Data**, with upstream's own script (needs `huggingface_hub`, `h5py`, `hdf5plugin`, `numpy`, `opencv-python` and FFmpeg; no login). It downloads into `cases/` and `data/` of the checkout, and rebuilds the 23 non-redistributed real videos:

   ```bash
   cd 4DCodeBench
   uv run --with huggingface_hub --with h5py --with hdf5plugin --with numpy --with opencv-python \
       python scripts/download_data.py --estimates
   ```

   For a few cases only, `scripts/fetch_case.py` (in this adapter) downloads the same files at pinned revisions and checks each against the Hub:

   ```bash
   # from src/4dcodebench; about 13 MB for B_01, 220 MB for a real case
   uv run scripts/fetch_case.py --repo /path/to/4DCodeBench --root /data/4dcb synthetic/B_01 real/abc_130k_01_dual_arm_robotic
   ```

5. **Scorer checkpoints** (about 6.7 GB). Request access to [facebook/dinov3-vitl16-pretrain-lvd1689m](https://huggingface.co/facebook/dinov3-vitl16-pretrain-lvd1689m) on Hugging Face and wait for approval, then:

   ```bash
   hf auth login                                   # a token of the approved account
   cd 4DCodeBench && scripts/download_checkpoints.sh /data/4dcb/checkpoints
   ```

6. **Images** (about 35 minutes), from the adapters repository root:

   ```bash
   bash src/4dcodebench/scripts/build_images.sh /path/to/4DCodeBench /data/4dcb/checkpoints
   ```

   This builds `4dcb/sim-base:dev`, `4dcb/agent:dev` and `4dcb/scorer:dev` with the upstream Dockerfiles, and `4dcb/scorer-checkpoints:dev`, the scorer with the checkpoints, for the verifier.

7. **Check the host** (read only):

   ```bash
   bash src/4dcodebench/scripts/vm_preflight.sh /path/to/4DCodeBench /path/to/4DCodeBench /data/4dcb/checkpoints
   ```

   The second argument is the directory holding `cases/` and `data/`: the checkout itself after `download_data.py`, or the `--root` of `fetch_case.py`.

## Troubleshooting

- **`reference data missing`** during generation: the download is incomplete. Rerun `download_data.py --estimates`, or pass `--skip-incomplete`.
- **The verifier fails with `scorer checkpoints missing`:** build `4dcb/scorer-checkpoints:dev` (step 6 with the checkpoint directory).
- **No `reward.json`, and `4dcodebench_failure.txt` in the trial:** the scorer crashed or timed out; see `verifier/4dcodebench_verifier.log`. This is an infrastructure error, not a score of 0.
- **Every geometry metric is `error`:** the world gate closed. Read `world_gate` in `verifier/4dcodebench/results/reward.detail.json` (for example a missing `solution/build.sh` or `world/dynamics/`).
- **Some metrics are `error` with "worker exited without a result" or `BrokenProcessPool`:** a scorer worker was probably OOM-killed; check `dmesg` for a memory-cgroup OOM kill and that the host has at least 72 GiB of RAM. On synthetic G_02, `interpenetration` = `error` is expected (the known exception above).
- **`4dcodebench-compare --atol 0` fails on `flow_distribution` alone, by about 0.001:** see [Notes & Caveats](#notes--caveats).
- **`harbor lint --select ALL` stops with `Lint failed (ValueError)` on Windows:** seen with Harbor 0.27.0; the default rules pass. Of the optional rules, `root-agent` (the agent runs as root, as upstream) and `unpinned-image` (the `FROM` images are local builds) are expected.

## Citation

```bibtex
@article{shen20264dcodebench,
  title={{4DCodeBench}: Benchmarking Agents on Inverse Graphics of Dynamic Scenes},
  author={Shen, Ruihong and Kova{\v{c}}i{\v{c}}, {\v{Z}}iga and Kulits, Peter and Wang, Xingrui and Li, Zizhang and Tenenbaum, Joshua B. and Yuille, Alan and Chen, Jieneng and Wu, Jiajun},
  journal={arXiv preprint arXiv:2610.03715},
  year={2026}
}
```

## Authors & Contributions

- Adapter: Zeqian Long (zeqian@stanford.edu).
- Benchmark: the 4DCodeBench authors listed in the citation.
- Questions about the adapter go to the adapters repository; questions about the benchmark go upstream.
