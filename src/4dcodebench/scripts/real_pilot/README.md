# GPU validation kit: real-world pilot and synthetic rerun

Two engineering checks of the adapter on one GPU host, set up once by `vm_setup.sh`:

- the **real-world pilot** (`run_pilot.sh`): diagnostic submissions on 3 released real cases,
  scored by the original scorer and the Harbor verifier (below);
- the **synthetic rerun** (`run_synthetic.sh`): the synthetic oracle check on the 8 cases
  affected by the liquid-world and memory changes, plus B_01 as a control (see
  [Synthetic rerun](#synthetic-rerun)).

Neither calls a model API. The real-world pilot is engineering validation of the real-world
split before any agent run. It is **not parity,
not an oracle and not an approved oracle exemption**: the submissions scored here are
diagnostic placeholders, and their metric values say nothing about any agent.

For each of 3 released real cases, the same submitted bytes are scored twice:

- by the **original 4DCodeBench scorer**, in the upstream scorer container, as
  `harness/runtime/score.py` scores a delivered run (`run_original_score.sh`);
- by the **Harbor verifier**, in a `harbor trial start -a oracle` trial of a diagnostic
  copy of the generated task whose oracle submits those bytes (`stage_submission.py`).

The two must agree **exactly** (`4dcodebench-compare --atol 0`: every reward key the same
state or the same number, the same gate verdicts). In addition, Harbor's `reward.json`
must equal `rewards.convert()` of both scorer outputs, and both sides must be shown to
have read the same files (SHA-256, before and after scoring).

| case | source | why |
|---|---|---|
| `real/abc_130k_01_dual_arm_robotic` | ABC-130K, redistributed | 251 frames at 640x480, 24 fps; robot and cloth; all 13 real metrics apply |
| `real/phys101_01_solid_object_dropped` | Phys101, redistributed | 38 frames at 1280x720, 30 fps (the cheapest); one of upstream's `TRANSPARENT_CASES`, so the five raster-video keys are `excluded`: covers that state |
| `real/internet_21_green_plastic_toy` | Pexels, **rebuilt** by the dataset's `prepare_videos.py` | 84 frames at 1280x720, 30 fps; covers the video-rebuild path and the published estimates on a rebuilt video |

Per case, five submissions, one per gate path of the scorer (`expected_gate` in `lib.sh`;
`check_submission.py --expect` checks each on the CPU before anything is scored):

- `smoke`: `smoke_world.py`'s placeholder scene (a static wall box and a moving cube,
  rasterised through `camera.json`, H.264 at the reference's frame count, size and frame
  rate). It opens both of the scorer's gates, so all applicable metrics run, including the
  four real-only ones (`flow_distribution`, `track2d_dtw`, `depth_error`,
  `uni3d_moge_scene`). It reads only the video's frame count, size and frame rate.
- `empty`: nothing submitted. It closes the video gate (`no_video`): the gate-closed path,
  where every applicable metric is `error` and the conversion gives its worst value.
- `shortvideo`, `nodynamics`, `invalidworld` (`derive_submission.py`, from `smoke`): one
  frame short (video gate closed, `video_mismatch`); no `world/dynamics/` (video gate open,
  world gate closed, `no_world`: render-side metrics computed, geometry metrics `error`);
  the static wall moved at one frame (world gate closed, `invalid_world`).

The first run on the GPU (2026-11-30) scored `smoke` and `empty`: 6 of 6 pairs passed. The
three defective variants were added afterwards and have been checked on the CPU only.

What the pilot cannot show: whether a *good* reconstruction scores well (the scene is
deliberately trivial); the `uncomputable` and metric-failure `error` states, unless they
occur; and any agent behaviour (installed-agent plumbing is the next step, not this one).

## What was verified locally (CPU only)

Reports in `local-checks.tar` of the transfer folder:

- `fetch_case.py`: every file checked against the Hub at the pinned revisions; each video
  checked against `metadata.jsonl` (decoded frame count, size, frame rate) and each mask
  against its video; the rebuilt video's source download recorded in `provenance/`.
- `check_real_case.py`: checksums, video decode, mask, and the shape of all seven estimate
  archives against the video and `config/sampling.py`.
- The adapter generated the three tasks; `check_task.py` passed (structure, `task.toml`,
  `instruction.md` == rendered `TASK.md`, agent side = context + video only, no private
  content or name on the agent side, verifier side = exactly the case's video, annotation
  and seven estimates, all matching `SHA256SUMS`); `harbor lint` (0.27.0, default rules)
  passed on the generated and the staged tasks.
- `check_submission.py`: upstream `checker` and the scorer's own `scorer.gate.gates()`
  against each case's real reference video: every submission takes its expected gate path,
  with upstream's own cause (15 of 15). The `build.sh` executable bit cannot be checked on
  Windows; the VM checks it again.

## Host

| | needed | notes |
|---|---|---|
| GPU | 1 NVIDIA GPU, at least 24 GB | the synthetic run used an RTX A6000 48 GB and peaked at 3.6 GiB; use the same type to stay comparable |
| CPU / RAM | at least 8 vCPUs and 72 GiB | the scorer is limited to 8 CPUs and 64 GiB on both sides (`SCORER_MEMORY_MB`); preflight fails under `MIN_HOST_MEM_GIB` (72). The first run's host had 14 vCPUs and 98 GiB |
| disk | 160 GiB free under Docker's root before the build, 250 GB total recommended | four images (sim-base 24.6, agent 28.5, scorer 35.1, scorer-checkpoints 48.4 GB, shared layers); the pilot's data and outputs are under 5 GB, the synthetic rerun needs 80 GiB more (about 19 GB of data, plus the copies the trials make) |
| software | Ubuntu 22.04, NVIDIA driver, Docker with Compose v2 and the NVIDIA container runtime, git, curl, ffmpeg, python3 | not every GPU image ships them: the 2026-12-09 host needed the driver, Docker, the NVIDIA Container Toolkit (`nvidia-ctk runtime configure --runtime=docker`) and ffmpeg installed first. Check with `docker run --rm --gpus all ubuntu nvidia-smi` |
| access | Hugging Face account with access to the gated `facebook/dinov3-vitl16-pretrain-lvd1689m` | for the checkpoints only; nothing else needs a login |

Time and cost: in the first run (smoke and empty, 3 cases), setup took 2 h 50 min, and
scoring the 6 pairs took 13 min (per pair at most 74 s original and 154 s Harbor, image
build included). In the second run (2026-12-09, same instance type, five variants on 3 cases,
then the synthetic rerun): setup 42 min, the pilot 24 min, the synthetic rerun 7 h. No model
API is called.
Terminate the instance as soon as the evidence is copied back: the first run's instance
stayed up about 6.5 h after its last experiment.

## Steps

### 1. On Windows: the transfer folder

Already built at `D:\Harbor\real-pilot\transfer` (rebuild after any local change):

```bash
# Git Bash, from the adapters repository root
bash src/4dcodebench/scripts/real_pilot/make_transfer.sh . /d/Harbor/real-pilot /d/Harbor/real-pilot/transfer
```

It holds the adapter branch as a git bundle (base commit in `BASE_COMMIT`), the working
tree of `src/4dcodebench` as an overlay with `OVERLAY.SHA256SUMS`, the pilot data
(`4dcb/`), the submissions, the local reports, and `TRANSFER.SHA256SUMS`.

### 2. Start the VM and copy the folder

Start a 1-GPU instance (see Host) from the Lambda console, then, with its address in `VM`:

```bash
VM=ubuntu@<address>
ssh "$VM" 'mkdir -p ~/4dcb-real-pilot'
scp -r /d/Harbor/real-pilot/transfer "$VM:~/4dcb-real-pilot/"
ssh "$VM"
```

### 3. On the VM: setup

```bash
cd ~/4dcb-real-pilot
(cd transfer && sha256sum -c --quiet TRANSFER.SHA256SUMS) && echo "transfer ok"
mkdir -p boot && tar -xzf transfer/adapter-overlay.tar.gz -C boot
P=boot/src/4dcodebench/scripts/real_pilot
cp $P/pilot.env.example $P/pilot.env        # edit only if the defaults do not fit
groups | grep -q docker || { sudo usermod -aG docker "$USER"; echo "log out and in again"; }
PILOT_ENV=$PWD/$P/pilot.env bash $P/vm_setup.sh tools
hf auth login                                # interactive; the token is never printed or stored by the pilot
PILOT_ENV=$PWD/$P/pilot.env bash $P/vm_setup.sh
```

`vm_setup.sh` resumes: each finished step leaves `setup/<step>.ok`. From here on, use the
scripts inside the adapter checkout it created:

```bash
R=~/4dcb-real-pilot/adapters/src/4dcodebench/scripts/real_pilot
cp ~/4dcb-real-pilot/boot/src/4dcodebench/scripts/real_pilot/pilot.env $R/pilot.env
bash $R/preflight.sh --gpu-container         # must end with "preflight: all checks passed"
```

### 4. Run the pilot

```bash
tmux new -s pilot        # or nohup; the run survives a dropped SSH session this way
bash $R/run_pilot.sh 2>&1 | tee ~/4dcb-real-pilot/run_pilot.console.log
```

It reruns preflight, records the environment, runs each case through `run_case.sh`, writes
the summary and archives the evidence. A failure stops that case at the failed stage
(`out/cases/<case>/<stage>.failed`), the other cases continue, and the run exits 1. After
fixing the cause, run the same command again: finished stages are skipped, and a scoring
stage gets a new attempt directory instead of overwriting the last.

Outputs, under `~/4dcb-real-pilot/out/`:

| path | content |
|---|---|
| `summary.md`, `summary.json`, `results.csv` | per pair: passed, gate verdicts, failed checks; per reward key: both readings, the Harbor reward; reading states reached |
| `cases/<case>/run.log` | every stage with its time and result |
| `cases/<case>/{data-check,task-check,submission-<v>}.json` | the CPU checks, rerun on the VM |
| `cases/<case>/original-<v>-a<N>/` | original side: `results/`, `workspace.before.json`, `workspace.after.json`, `scorer.log`, `exit_status` |
| `trials/<case>-<v>-a<N>/` | Harbor trial: `result.json`, `agent/`, `artifacts/workspace/`, `verifier/reward.json`, `verifier/4dcodebench/results/`, `verifier/4dcodebench_readings.json` |
| `cases/<case>/verify-<v>.json`, `compare-<v>.txt` | the pair verdict and the side-by-side comparison |
| `environment.txt`, `preflight.txt`, `pilot.log` | host, versions, image IDs, checkpoint checksums |

Pass criterion: `summary.md` shows every pair passed (`15/15` with the five variants) and
`overall: PASSED`; every case reached `done`. The coverage table should show a number for each of the four real-only
metrics on at least one case, and `excluded` on `phys101_01_solid_object_dropped`.

### 4b. Run the synthetic rerun

On the same host, after the pilot (it reuses the setup and the preflight):

```bash
tmux new -s synthetic
bash $R/run_synthetic.sh 2>&1 | tee ~/4dcb-real-pilot/run_synthetic.console.log
```

See [Synthetic rerun](#synthetic-rerun) for what it does and its pass criterion.

### 5. Collect the evidence

```bash
# on the VM (run_pilot.sh already did this; rerun after a manual rerun of one case)
bash $R/collect.sh archive
# on Windows
scp "$VM:~/4dcb-real-pilot/real-pilot-evidence.tar.gz*" "$VM:~/4dcb-real-pilot/synthetic-rerun-evidence.tar.gz*" /d/Harbor/real-pilot/
cd /d/Harbor/real-pilot && sha256sum -c real-pilot-evidence.tar.gz.sha256 synthetic-rerun-evidence.tar.gz.sha256
mkdir -p evidence && tar -xzf real-pilot-evidence.tar.gz -C evidence && tar -xzf synthetic-rerun-evidence.tar.gz -C evidence
```

Also copy `~/4dcb-real-pilot/setup/` logs if a setup step failed (they are in the archive
when it exists).

### 6. Terminate the VM

Only after the archive's checksum matched on Windows. Terminate the instance from the
Lambda console (Instances, select, Terminate); stopping is not enough to end billing on
instances without persistent storage. The scorer-checkpoints image contains the gated
DINOv3 weights: never `docker push` it.

## Synthetic rerun

The synthetic oracle check of the adapter README (the original scorer's `--sanity` reading
against the Harbor oracle trial, exact equality) ran on all 100 synthetic cases on
2026-11-24/25, with the reference worlds as published and a 32 GiB scorer limit. Every
reading agreed on every case, but 8 cases did not compute every metric, identically on both
sides: the 6 liquid-only worlds (world gate closed: no `dynamics/`) and G_02 and S_02 (a
scorer worker OOM-killed at 32 GiB). `run_synthetic.sh` reruns exactly those 8 with the
adapter's two changes (the restored empty `dynamics/`, 64 GiB), plus B_01, whose every
metric was 1.0, as an unchanged control.

Per case (`$SYNTHETIC_OUT/cases/<case>/`, each stage resumable):

1. `fetch_case.py` downloads the case into `$SYNTHETIC_HOME` (public, no login; about 19 GB
   for the 9 cases, G_02 alone 9.8 GB) and `sha256sum -c` checks it;
2. the adapter generates the task, `harbor lint` passes, and `task.toml` sets the 64 GiB;
3. the original scorer (`run_original_sanity.sh`) scores a hard-link copy of the case data,
   so whatever it writes never reaches the pristine data or the task;
4. the Harbor oracle trial;
5. the world Harbor handed to the verifier is compared with the pristine reference world:
   identical, except the empty `dynamics/` restored in a liquid-only world;
6. `4dcodebench-compare --atol 0`.

During both scoring runs, `docker stats` is sampled every few seconds and the kernel log's
memory-cgroup OOM kills are counted before and after. `summarize_synthetic.py` then writes
`summary.md`, `summary.json` and `results.csv`, and the evidence goes to
`~/4dcb-real-pilot/synthetic-rerun-evidence.tar.gz` (without the data copies and the
submitted worlds, which are replaced by their checksum lists).

Pass criterion (`summary.md`, `overall: PASSED`), on every case: every stage done; exact
agreement; the submitted world is the reference world; both gates open and no `error`
reading on either side; Harbor `executable` 1; the verifier restored the reference
`dynamics/` exactly on the 6 liquid-only cases; no OOM kill; B_01 still 1.0 on every
applicable metric. The peak memory column records how much of the 64 GiB G_02 and S_02
used. One documented exception (`KNOWN_EXCEPTIONS` in `summarize_synthetic.py`; adapter
README, Changes relative to upstream): on G_02, `interpenetration` = `error` on both sides
with memory-cgroup OOM kills is reported as `yes (known exception)`, not as a failure; every
other check still applies to G_02.

Time: allow 7 h for the 9 cases, one at a time, plus about 30 min of download. Disk:
`MIN_FREE_GIB_SYNTHETIC` (80 GiB) free under `$PILOT_ROOT` and Docker's root.

**Result, 2026-12-09** (1× RTX A6000, driver 620.73.04, 14 vCPUs, 98 GiB, Docker 29.10.1,
Harbor 0.27.0; evidence in `D:\Harbor\real-pilot\evidence-2026-12-09`, not in this
repository). Every reading agreed exactly on all 9 cases, and `executable` was 1 on all 9.

- The 6 liquid-only cases: the reference `dynamics/` was restored, the gate was open, and every metric was computed.
- S_02: no `error`, with a peak of 39 GiB.
- B_01: still 1.0 on its 14 applicable metrics.
- G_02: `interpenetration` = `error` on both sides. A worker was OOM-killed at the 64 GiB limit, on each side.

  A further diagnostic run scored G_02 on the original side only, at 88 GiB (`SCORER_MEMORY_MB=90112`). It hit the limit too, at 87.2 GiB, with the same 18 readings. Memory sat near 41 GiB until the `interpenetration` pool started, then grew by about 20 GiB a minute.

  This run was scored before `KNOWN_EXCEPTIONS` existed, so its `summary.md` says 8/9. Re-summarizing the same evidence with the current script gives `overall: PASSED`, with G_02 as the known exception.

The real-world pilot on the same host passed 15/15.

**The earlier runs, for reference.** First check, synthetic/B_01 (RTX A6000 48 GB, driver
580.119.02, Docker 29.10.0, Harbor 0.27.0, adapter `20c9878`): the original scorer twice
and the Harbor oracle twice, all 18 readings and both gate verdicts identical across the
four runs; the 14 applicable metrics 1.0; each Harbor oracle trial 130–140 s once the images
were built; peak GPU memory 3.6 GiB. The 100-case run (same host, three cases at a time):
9.9 h of wall clock, a median Harbor trial of 407 s and at most 2040 s, peak GPU memory
17.8 GiB summed over the concurrent containers; the data was checked against SHA-256 before
and after. On an isolated copy of B_09 with an empty `world/dynamics/` added by hand, both
sides passed the gate and agreed exactly, with the world metrics at their ceiling.
`tests/test_recorded_outputs.py` pins the reward conversion and the comparison to recorded
scorer outputs of B_01 (gate open), B_09 (world gate closed) and S_02 (one metric `error`).

## Agent reconstructions (stage 2, not in this repository)

After the diagnostic run, two cases were reconstructed by Codex 0.172.0 (`gpt-6.2-astra`)
and the frozen output of each was scored by both sides (`verify_pair.py --mode agent`):
`abc_130k_01_dual_arm_robotic` agreed on all 18 readings; `internet_21_green_plastic_toy`
on 17, with `flow_distribution` 0.0017 apart; rescoring that submission gave this key a
different value on every run, on each side (adapter README, Notes & Caveats). This is not
parity.

The agent configuration was not Harbor's standard one. The ChatGPT workspace used enforces
managed Codex settings that reject Harbor's `--dangerously-bypass-approvals-and-sandbox`,
so Codex ran under its own workspace-write sandbox, with a wrapper agent and seccomp and
AppArmor profiles that let its bubblewrap sandbox and the GPU work in the agent container.
That tooling depends on the account, departs from the upstream agent environment, and is
kept with the stage 2 evidence (`local-adapter-changes.patch`) rather than in the adapter.
Parity needs an account without those managed settings and Harbor's standard agent.

## Files

| file | role |
|---|---|
| `pilot.env.example` | every path, case, image and version the scripts use |
| `lib.sh` | shared helpers (configuration, logging, stage markers) |
| `vm_setup.sh` | resumable host setup: uv and Harbor, upstream checkout, adapter, data, checkpoints, images |
| `preflight.sh` | read-only host checks |
| `run_pilot.sh` | the whole pilot |
| `run_case.sh` | one case, resumable by stage |
| `run_original_score.sh` | the original scorer on one submission |
| `stage_submission.py` | the diagnostic task that submits a fixed submission through Harbor's oracle agent |
| `verify_pair.py` | the per-pair verdict |
| `aggregate_pilot.py` | summary, CSV and coverage |
| `collect.sh` | environment record and evidence archive |
| `smoke_world.py` | the placeholder submission |
| `derive_submission.py` | the three defective variants of it |
| `run_synthetic.sh` | the synthetic rerun, resumable by case and stage |
| `summarize_synthetic.py` | its world check, summary and pass verdict |
| `check_real_case.py`, `check_task.py`, `check_submission.py` | the CPU checks |
| `make_transfer.sh` | the transfer folder, built locally |
