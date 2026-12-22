# TwinEnv-Bench Harbor Adapter

## Overview

This adapter converts [**TwinEnv-Bench v1.0**](https://github.com/TraceLite-AI/TwinEnv-Bench) (**93 Verified Explicit-Contract Balanced-3 counterfactual OS environment adaptation tasks** × 2 paired `base` / `target` cells = **186 Harbor tasks**) into Harbor format.

- **Source Benchmark**: [TraceLite-AI/TwinEnv-Bench](https://github.com/TraceLite-AI/TwinEnv-Bench) (pinned full commit `3f164fc0f9d9c4755ab0ec5e4dd3486cef8e3d47`)
- **Dataset Size**: **186 Harbor tasks** (`93 base + 93 target`, full split) and **62 Harbor tasks** (`31 mechanisms × 1 task × 2 cells`, `--split parity` stratified 33.3% subset)
- **Canonical Primary Metric**: **End-to-End Target Pass@1** (`P0`, all tasks, refusals scored as `0` — 1:1 aligned with Harbor mean reward), alongside paired `base`+`target` mean reward
- **Oracle Verification**: **186 / 186** full (`Mean = 1.000`, `0` exceptions, submitted in `oracle/full_186_result.json`) and **62 / 62** parity split (`Mean = 1.000`, `0` exceptions, `oracle/result.json`) on Harbor `0.26.0`
- **Adapter PR**: [harbor-framework/adapters#158](https://github.com/harbor-framework/adapters/pull/158)
- **Dataset PR**: [harbor-framework/harbor-datasets#350](https://github.com/harbor-framework/harbor-datasets/pull/350)
- **Public Hub & Resources**: [Harbor Hub](https://hub.harborframework.com/datasets/tracelite-ai/twinenv-bench) | [Hugging Face Dataset](https://huggingface.co/datasets/TraceLite-AI/TwinEnv-Bench) | [Leaderboard](https://tracelite.ai/twinenv-bench.html)

## What is TwinEnv-Bench?

TwinEnv-Bench evaluates whether coding agents write software that survives **controlled single-variable OS and runtime environment shifts**. Every task specifies an explicit functional contract and ships as a **counterfactual twin pair**:

- **`base` cell**: a standard Linux development container (`x86_64`, UTF-8, UTC, GNU coreutils, Python 3.12, writable rootfs, normal egress).
- **`target` cell**: an identical prompt and workspace paired with **one declared OS/runtime shift** drawn from **31 verified mechanisms** across **5 layers** (`E1` Filesystem & Storage, `E2` Toolchain & Runtimes, `E3` Execution Context & Locale, `E4` Boundaries & Network/Clock/Limits, `E5` Residual State & External Reliability), strictly balanced at 3 tasks per mechanism (`31 × 3 = 93` tasks) across two exposure regimes (`interactive_exposed` vs `deployment_latent`) and 4 runtime profiles (`base_container` 43, `variant_sandbox` 39, `host_isolated` 8, `host_scheduled` 3).

A task passes only when deterministic post-termination verification (`verify.sh`) confirms that the agent's deliverable satisfies the contract inside the actual cell environment.

## Adapter Features

- **Template-driven task generation**: Renders `task.toml`, `instruction.md`, `environment/Dockerfile`, `solution/solve.sh`, and `tests/test.sh` from `src/twinenv_bench/task-template/`.
- **Zero local base image build & digest-pinned images**: All generated Dockerfiles (including the custom `E2.1-05` Python 3.14 stage `python:3.14-slim-bookworm@sha256:4d84f2ac...`) and Docker Compose sidecars (`tlsbx-proxy`, `tlsbx-mitm`, `tlsbx-resolver`) pull from digest-pinned public images (`ghcr.io/tracelite-ai/twinenv-v2:*@sha256:...`). Source auto-fetch pins the full 40-char commit via `git fetch --depth 1 origin <FULL_SHA>`. Set `TWINENV_USE_LOCAL_IMAGES=1` to use local tags built from source.
- **Full fidelity across all 4 runtime profiles**: Preserves upstream per-profile resource budgets (`base_container` / `host_scheduled`: `1500 MB` + `pids_limit: 512`; `host_isolated`: `4096 MB` + `pids_limit: 1024`; `variant_sandbox`: `BASE` `4096 MB` + `mem_reservation: "4g"` + `pids_limit: 1024` merged with variant flags or overridden via `docker_replace`), `verify_user` fallback to the cell user on `host_isolated` / `host_scheduled` (e.g. `agent` on `E5.1-01`), upstream `variant_setup` → task `setup.sh` initialization order, `--privileged` (`ext4` casefold loop mounts), `--read-only`, `--tmpfs`, `--cap-drop`/`--cap-add`, `--dns` + `dnsmasq` resolver sidecar (`dns-sandbox-resolver`), `--network none`, `umask` isolation (`BASH_ENV` for agent vs `umask 022` for verify), non-root `[agent].user`, and internal-network TinyProxy/MITM sidecars.
- **Anti-leakage & startup healthcheck**: Unconditionally removes `/opt/probe` (upstream probe/taxonomy helpers) in all generated Dockerfiles and `twinenv_init.sh`, and emits `[environment.healthcheck]` (`test -f /logs/.twinenv_ready`) on every init-script cell so container setup (loop mounts, MITM CA installation, `dnsmasq`, background daemons) finishes cleanly before the agent starts.
- **Hardened, upstream-faithful verification (`test.sh`)**: Clears both stale `reward.txt` and `reward.json`, uses trusted `/bin/*` absolute paths for harness commands, scores all deterministic non-zero `verify.sh` exits (`RC 1..125`, including `FAIL:` assertions and Python tracebacks caused by missing/malformed agent outputs) as `reward.txt = 0`, and flags only staging failures, `RC >= 126` (exec/signal/OOM), or explicit upstream judge/fixture setup errors as Harbor verifier errors.
- **Stratified `--split parity` support**: Deterministically selects 1 task per mechanism (alphabetically first `task_id` across all 31 mechanisms × 2 cells = 62 Harbor tasks), preserving exact 1/3 proportions across E1–E5, both exposure regimes, and all 4 runtime profiles.
- **Profile-matched custom parity agent (`TwinEnvParityAgent@1.1.0`)**: Implements Harbor `BaseAgent` in `src/twinenv_bench/agent.py` dispatching per `[metadata].runtime_profile` and `[metadata].upstream_timeout_sec`: exact `envbench.py` / `host_runner.py` loop (`bash`+`finish`, `max_steps=40`, 30k truncation, single nudge) on `base_container`/`host_scheduled`, exact `suite_runner.py` schema/timeout formatting on `variant_sandbox`, and exact `supplement/protocol.py` + `supplement/agent_loop.py` loop (Prompt B, single `bash(command)` tool, fixed 120s timeout, 6,000-char `3000+2500` labelled `[stderr]` truncation, unbounded wall-clock, immediate `"done"` stop on first non-tool reply, 6 linear-backoff retries) on `host_isolated`.

## Generated Task Structure

```text
<output-dir>/
├── dataset.toml
└── <task-id>-<base|target>/
    ├── task.toml                # [task] name/authors, [metadata], [verifier], [agent], [environment]
    ├── instruction.md           # Verbatim upstream task prompt
    ├── environment/
    │   ├── Dockerfile           # Pulls ghcr.io/tracelite-ai/twinenv-v2:*, copies workspace/, runs build setup
    │   ├── docker-compose.yaml  # Emitted when cell needs sidecars, --privileged, --read-only, caps, tmpfs, or init
    │   ├── twinenv_init.sh      # Runtime setup hook (when setup requires mounts/daemons/iptables/MITM CA)
    │   └── workspace/           # Agent-visible workspace files
    ├── solution/
    │   ├── solve.sh             # Oracle wrapper applying cell umask/rlimits and invoking ref.sh
    │   └── ref.sh               # Upstream verified oracle reference solution
    └── tests/
        ├── test.sh              # Stages judge/setup_files, runs verify.sh, writes /logs/verifier/reward.txt
        ├── verify.sh            # Upstream deterministic post-termination verifier
        ├── judge/               # (Optional) hidden grading fixtures mounted only at verification time
        └── setup_files/         # (Optional) hidden setup fixtures if referenced by verify.sh
```

## Run Evaluation / Harness

### 1. Run from Harbor Registry (Recommended)

```bash
# Oracle verification on the published dataset (zero prerequisite image builds)
harbor run -d tracelite-ai/twinenv-bench -a oracle -n 8

# Run with standard Harbor CLI agents
harbor run -d tracelite-ai/twinenv-bench -a terminus-2 -m openai/gpt-6.1-sol -n 4
harbor run -d tracelite-ai/twinenv-bench -a codex -m openai/gpt-6.1-sol -n 4

# Run the stratified 62-task parity subset
harbor run -d tracelite-ai/twinenv-bench@parity -a oracle -n 8
```

### 2. Run from Local Generated Path or Config YAML

```bash
# Using the reference config (oracle default; edit to switch agents)
harbor run -c src/twinenv-bench/run_twinenv-bench.yaml

# Run locally with the matched TwinEnvParityAgent
PYTHONPATH=src/twinenv-bench/src harbor run \
  -p datasets/twinenv-bench \
  -a twinenv_bench.agent:TwinEnvParityAgent \
  -m deepseek/deepseek-v4.1-flash -n 4
```

## Usage: Create Task Directories

Run from `src/twinenv-bench/` via `uv run`:

```bash
cd src/twinenv-bench

# Full dataset (93 canonical tasks x 2 cells = 186 Harbor tasks; auto-clones pinned commit 3f164fc)
uv run twinenv-bench --output-dir /path/to/datasets/twinenv-bench --overwrite

# Stratified parity subset (31 mechanisms x 1 task x 2 cells = 62 Harbor tasks)
uv run twinenv-bench --split parity --output-dir /path/to/datasets/twinenv-bench-parity --overwrite

# Subset by task IDs or local TwinEnv-Bench checkout
uv run twinenv-bench \
  --source-dir /path/to/TwinEnv-Bench \
  --task-ids E1.2-01-crlf-refund-report E2.1-02-pyold-isoz-sessions \
  --limit 2 \
  --output-dir /tmp/twinenv-smoke \
  --overwrite
```

Supported CLI flags: `--output-dir` (required), `--source-dir`, `--source-commit`, `--split {full,parity}`, `--task-ids` (`--tasks`), `--cells`, `--limit`, `--overwrite`.

## Comparison with Original Benchmark (Parity)

Matched parity was evaluated on the stratified `--split parity` subset (**31 canonical tasks × 2 paired cells = 62 Harbor tasks**, exact 1/3 coverage across all 31 mechanisms and 5 layers, with all four runtime profiles and both exposure regimes represented) using the **identical agent loop** (`TwinEnvParityAgent` on Harbor vs upstream `run.py` on Original) and **identical model and endpoint** (`deepseek-v4.1-flash` / `DeepSeek-V4.1-Flash-1017`, `K = 3` runs per side). Scores are reported as **mean ± sample SEM**.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|-------|-------|--------|----------------|--------------|----------------------|--------------------|
| twinenv-parity-agent@1.1.0 | deepseek/deepseek-v4.1-flash-1017 | All-Cells Pass@1 (%) | 3 | 62 (33.3%; R1 valid n=61) | 82.26 ± 0.9312 | 81.09 ± 0.4407 |
| twinenv-parity-agent@1.1.0 | deepseek/deepseek-v4.1-flash-1017 | Target Pass@1 (%) | 3 | 31 (33.3%; R1 valid n=30) | 64.52 ± 1.8624 | 65.23 ± 1.9956 |
| twinenv-parity-agent@1.1.0 | deepseek/deepseek-v4.1-flash-1017 | Base Pass@1 (%) | 3 | 31 (33.3%) | 100.00 ± 0.0000 | 96.77 ± 1.8624 |

The table above reports the **strict zero-exception valid-trial denominator** tracked per-trial in `attempt_ledger.json` (`186/186` valid Original trials with `0` invalids, all routed to dated snapshot `DeepSeek-V4.1-Flash-1017`; `185/186` zero-exception Harbor trials with `1` `AgentTimeoutError` on `e2-2-01-nocc-crcmod-verify-target` in Run 1 explicitly excluded from the strict valid denominator, while Harbor `0.26.0` natively graded it `reward=1.0` under `has_valid_reward=true`; including that graded trial yields All-Cells `81.18 ± 0.5376%`, Target `65.59 ± 2.1505%`, Base `96.77 ± 1.8624%` — both denominators overlap Original on all 3 metrics):
- **All-Cells (62; R1 valid n=61)**: Original `[80.65, 82.26, 83.87]` vs Harbor `[81.97, 80.65, 80.65]`
- **Target (31; R1 valid n=30)**: Original `[61.29, 64.52, 67.74]` vs Harbor `[66.67, 67.74, 61.29]`
- **Base (31)**: Original `[100.00, 100.00, 100.00]` vs Harbor `[96.77, 93.55, 100.00]` (all 3 Base misses verified as model-side bugs in `verify_out`: `E3.1-07` ×1 where the model forced `LC_ALL=C sort` in `restore_latest.sh`; `E5.1-01` ×2 where the model formatted `Decimal` totals as `1035.87` instead of `1035.870`)
- **Per-Profile Pooled Target Match (`3` runs, strict zero-exception)**: `base_container` `20/30 (66.7%)` vs `20/30 (66.7%)`; `variant_sandbox` `27/42 (64.3%)` vs `29/41 (70.7%)`; `host_isolated` `9/15 (60.0%)` vs `9/15 (60.0%)`; `host_scheduled` `4/6 (66.7%)` vs `2/6 (33.3%)`.
- **Exact Artifact Revisions (Historical Parity vs. Post-Fix Full Oracle)**:
  - **Dec 15, 2026 Matched Parity Runs (`3 × 62` model runs + `62 / 62` parity Oracle `oracle/result.json`)**: recorded on adapter revision `8d2e5ee6aee1ff32517dee176b103ef335d6bd72` (`8d2e5ee`) and `harbor-datasets#350` revision `86219026148b9369d2c9b0189aa8d46ead1d1b49` (`8621902`, e.g. `e5-1-01-stale-bytecode-tariff-base` checksum `c5861ba1…`).
  - **Dec 21, 2026 Post-Fix Full Oracle (`186 / 186 = 1.000`, `0` exceptions, `oracle/full_186_result.json`)**: recorded on adapter revision `e6d5a2c4e1727f27e09591704c402cc9f50f5755` (`e6d5a2c`) and `harbor-datasets#350` revision `2d5f60f430f24195a0b5b0aaef2e610e88393b01` (`2d5f60f`, e.g. `e5-1-01-stale-bytecode-tariff-base` checksum `63269e34…`, including `verify_user` fallback to `agent`, per-profile resource limits, `reward.json` cleanup, and `variant_setup`-first init order).

- **Original Benchmark Repository**: https://github.com/TraceLite-AI/TwinEnv-Bench/tree/3f164fc0f9d9c4755ab0ec5e4dd3486cef8e3d47
- **Dataset PR**: https://github.com/harbor-framework/harbor-datasets/pull/350
- **Adapter PR**: https://github.com/harbor-framework/adapters/pull/158
- **Parity Results PR**: https://huggingface.co/datasets/harborframework/parity-experiments/discussions/360 (direct push blocked by HF's 1,000,000-file repository cap at `1,347,979` files; full pinned artifact mirror with `attempt_ledger.json` and `oracle/full_186_result.json`: https://huggingface.co/datasets/TraceLite-AI/twinenv-bench-harbor-parity/tree/810656588c005dfdeb96467268a9916509dbd818)

### Reproduction Commands

> To reproduce the exact historical Dec 15, 2026 parity task checksums (e.g., `c5861ba1…` on `E5.1-01` base), check out adapter commit `8d2e5ee6aee1ff32517dee176b103ef335d6bd72` or dataset commit `86219026148b9369d2c9b0189aa8d46ead1d1b49`. Running on the current PR head (`e6d5a2c` / `2d5f60f`) reproduces the post-fix task definitions verified by the `186 / 186` full Oracle.

```bash
# 1. Prepare upstream TwinEnv-Bench at pinned commit and generate the 62-cell parity split
git clone https://github.com/TraceLite-AI/TwinEnv-Bench.git /tmp/TwinEnv-Bench
git -C /tmp/TwinEnv-Bench checkout 3f164fc0f9d9c4755ab0ec5e4dd3486cef8e3d47
(cd /tmp/TwinEnv-Bench && python3 fetch_tasks.py --data data && bash pull_images.sh)

cd src/twinenv-bench
uv run twinenv-bench --source-dir /tmp/TwinEnv-Bench --split parity \
  --output-dir /tmp/twinenv_parity --overwrite

# Extract the exact 31 deterministic parity task IDs (alphabetically first task_id per mechanism)
PARITY_IDS=($(PYTHONPATH=src python3 -c '
import json, pathlib
from twinenv_bench.adapter import select_parity_task_ids
rows = [json.loads(l) for l in pathlib.Path("/tmp/TwinEnv-Bench/data/tasks.jsonl").read_text().splitlines() if l.strip()]
print(" ".join(select_parity_task_ids(rows)))
'))

export LLMGATEWAY_API_URL="https://zgc.apihy.com/v1"
export LLMGATEWAY_API_KEY="<your-key>"

# 2. Paired run order: run Repeat 1 on both sides first and verify before scaling to Repeats 2-3
(cd /tmp/TwinEnv-Bench && python3 run.py --task "${PARITY_IDS[@]}" --cells base,target \
  --mode agent --model deepseek-v4.1-flash --repeats 1 --jobs 6 --out results/orig_parity_r1)
PYTHONPATH=src harbor run -p /tmp/twinenv_parity \
  -a twinenv_bench.agent:TwinEnvParityAgent \
  -m deepseek/deepseek-v4.1-flash -n 6 -o results/harbor_parity_r1

# 3. Once Repeat 1 parity is confirmed, scale symmetrically to Repeats 2 and 3
for r in 2 3; do
  (cd /tmp/TwinEnv-Bench && python3 run.py --task "${PARITY_IDS[@]}" --cells base,target \
    --mode agent --model deepseek-v4.1-flash --repeats 1 --jobs 6 --out "results/orig_parity_r${r}")
  PYTHONPATH=src harbor run -p /tmp/twinenv_parity \
    -a twinenv_bench.agent:TwinEnvParityAgent \
    -m deepseek/deepseek-v4.1-flash -n 6 -o "results/harbor_parity_r${r}"
done
```

### Standard Harbor Agent Generalization (Full 186 Tasks, Harbor `0.26.0`)

In addition to matched custom-agent parity, we validated generalization with standard Harbor agents across the full 186-task suite (`1,282` total trials = `1,116` `terminus-2` + `166` `codex@0.172.0`):
- **`terminus-2` (1,116 runs, 0 exceptions; 93 Base `K=1` + 93 Target `K=3`)**: `gpt-6.1-sol` **97.8% → 64.9%** (`57.0% Pass^3`), `hy4-flash` **95.7% → 36.9%** (`22.6% Pass^3`), `deepseek-v4.1-flash` **98.9% → 18.3%** (`15.1% Pass^3`).
- **`codex@0.172.0` (`gpt-6.1-sol`, `K=1`, 83 attempted pairs = 166 cells; 76 zero-exception matched pairs)**: **97.4% Base → 56.6% Target**. Accounting of the 17 non-clean pairs: **10** structurally non-installable pairs pre-excluded before running (all 9 `E4.2` network/proxy/DNS tasks + `E4.1-04` read-only rootfs, where in-container agent installation is blocked by the shift itself), leaving `83` attempted pairs (`166` trials); of those 83 pairs, **7** hit target-side runtime/TLS setup errors during agent install/init (3 `E4.3` `libfaketime` TLS certificate validation, 2 `E4.1-07`/`E4.1-08` `cap_drop: ALL` `apt-get`, 1 `E2.3-09` BusyBox `PATH`, 1 `E3.1-02` GBK `dpkg`), leaving **76** zero-exception matched pairs (`93 - 10 - 7 = 76`).

## Notes & Caveats

- **Why verification runs inside the task container (not `environment_mode = "separate"`)**: All 93/93 upstream `verify.sh` scripts test whether the agent's deliverable functions *under the cell's active OS/runtime shift* (e.g., `TZ`, `LC_ALL`, `ulimits`, `read-only` rootfs, `ext4` casefold loop volume, Python 3.8/3.14, TinyProxy/MITM sidecars, `cron`, non-root `verify_user`). Harbor mounts `/tests` (containing `verify.sh` and hidden `judge/` fixtures) only during the post-termination verifier phase after the agent container stops executing agent turns, matching upstream TwinEnv-Bench's host-isolated post-termination staging (`envbench.py` / `suite_runner.py` / `host_runner.py`).
- **Prebuilt image & source pinning**: All 7 GHCR base/sidecar images plus the custom `E2.1-05` Python 3.14 stage (`python:3.14-slim-bookworm@sha256:4d84f2ac...`) in `PREBUILT_IMAGES` are pinned by immutable `@sha256:...` digest, and `fetch_source_repo()` fetches the exact full 40-char commit SHA via `git fetch --depth 1 origin <FULL_SHA>` so future upstream commits cannot push the pin out of a shallow clone window. The GHCR tag name retains its publication suffix (`-v2.0`) for backward compatibility with already-published digests; all benchmark documentation and releases are unified under **TwinEnv-Bench v1.0**.
- **Anti-leakage (`/opt/probe` removal) & startup healthcheck**: All generated Dockerfiles and `twinenv_init.sh` scripts unconditionally run `rm -rf /opt/probe`, verified across all `39/39` `variant_sandbox` target containers alongside all `25/25` upstream `variants.py` `check` assertions. Cells using `twinenv_init.sh` emit `[environment.healthcheck]` checking `/logs/.twinenv_ready` (works under both writable and `read_only: true` rootfs) so setup completes before the agent starts.
- **Task timeouts & per-profile resources**: `[metadata].upstream_timeout_sec` preserves exact upstream budgets (`1200s` for 83 tasks, `1500s` for `E4.3-02`/`E4.3-04`, omitted/unbounded for the 8 `host_isolated` tasks matching `supplement/agent_loop.py`), while outer Harbor `[agent].timeout_sec` adds a `+300s` cushion (`1500s` / `1800s`, and `3600s` outer guard for unbounded `host_isolated`). Container resources match upstream runners per profile (`base_container` / `host_scheduled`: `1500 MB`, `2` CPUs, `pids_limit: 512`; `host_isolated`: `4096 MB`, `2` CPUs, `pids_limit: 1024`; `variant_sandbox`: `BASE` `4096 MB`, `mem_reservation: "4g"`, `2` CPUs, `pids_limit: 1024` merged with variant flags or replaced via `docker_replace`).
- **Reward-file hygiene, trusted paths & verifier-error classification (`test.sh`)**: `task-template/tests/test.sh` removes both stale `reward.txt` and `reward.json` (protecting against pre-written `reward.json` even on Harbor baselines prior to `v0.26.0` `_remove_reward_files`), invokes `/bin/bash`, `/bin/rm`, `/bin/mkdir`, `/bin/cp`, `/bin/cat`, `/bin/grep`, and `/bin/su` via trusted absolute paths to avoid `PATH` shadowing, and preserves upstream scoring semantics: staging failures, `RC >= 126` (exec/signal/OOM), and explicit upstream judge/fixture setup failures omit `reward.txt` and exit non-zero (Harbor verifier error), whereas all other deterministic non-zero exits (`RC 1..125`, including `FAIL:` verdicts and Python tracebacks caused by missing/malformed agent outputs such as `E1.2-01` or `E4.4-03`) score `0`.
- **`umask` isolation, `verify_user` & runtime setup order**: For `umask` shift cells (`E3.2-12-umask-nested-publish`, `NV41-umask-shared-ledger-append`), the Dockerfile sets `ENV BASH_ENV="/etc/twinenv_bashrc"` so non-interactive agent `bash -c` invocations inherit the target cell `umask`, while `test.sh` runs `unset BASH_ENV; umask 022` before launching `verify.sh`. On `host_isolated` and `host_scheduled` tasks without an explicit `verify_user` (e.g. `E5.1-01-stale-bytecode-tariff`), verification defaults to the cell user (`agent`) matching upstream `host_runner.py`. On cells with runtime initialization (`twinenv_init.sh`), sidecar readiness (`dns`/`mitm`) and `variant_setup` execute strictly before task `setup.sh`, matching upstream `sbx.py` → `suite_runner.py`.
- **`TwinEnvParityAgent` stderr separation & timeout partial output**: Because Harbor's Docker backend merges container stderr into stdout (`stderr=STDOUT`) and discards partial stdout on `exec` timeouts, `TwinEnvParityAgent` captures stderr via a per-call random sentinel on `host_isolated` cells and wraps commands under in-container `timeout -k 5 <timeout>` inside a `+15s` outer exec cushion across all three `bash`/`finish` profiles (`variant_sandbox`, `base_container`, and `host_scheduled`), preserving partial stdout on timeouts verbatim.
- **Host-wrapper cells & standard Harbor agent boundary (`7 / 186` cells = `3.8%`)**: Exactly 7 target cells across 4 `variant_sandbox` mechanisms require host-level `exec_shell` / `exec_wrapper` injection: `env-minimal` (`2` cells: `E3.2-01-envmin-shell-plan-target`, `E3.2-02-envmin-tz-metering-target`), `net-allowlist` (`1` cell: `E4.2-04-allowlist-gh-archive-dep-target`), `sh-mksh` (`2` cells: `E2.3-01-mksh-bundle-budget-target`, `E2.3-02-mksh-release-notes-target`), and `tty-pty` (`2` cells: `E3.2-11-pty-merge-autoedit-target`, `NV37-pty-ps-sweep-guard-target`). `tests/test.sh` and `TwinEnvParityAgent` apply all 4 wrappers verbatim via host-side `[metadata].exec_shell` / `exec_wrapper` without leaking hints into the container. Standard Harbor CLI agents (`terminus-2`, `codex`, etc.) do **not** read those metadata wrappers, so standard-agent generalization numbers on those 7 cells are not measured under strict upstream wrapper conditions (exclude those 7 cells when strict upstream wrapper equivalence is required for third-party Harbor agents).
- **Cgroup memory overcommit (`lim-overcommit`) & custom DNS (`dns-sandbox-resolver`)**: For `E4.5-01` and `E4.5-02` (`lim-overcommit`), `adapter.py` honors upstream `docker_replace` by omitting `memory_mb` in `task.toml` and emitting `mem_reservation: "4g"` in `docker-compose.yaml` so `/sys/fs/cgroup/memory.max` reads `max` (matching upstream `--memory-reservation 4g` with no hard limit; verified Oracle PASS + Naive FAIL). For `E4.2-02` and `E4.2-03` (`dns-sandbox-resolver`), `adapter.py` runs a `tlsbx-resolver` sidecar with `dnsmasq` bound to `172.30.0.53` on the shared pod loopback (`network_mode: "service:tlsbx-resolver"`), resolving `*.sandbox.internal` to `172.30.0.53` and forwarding external lookups to `8.8.8.8` with zero subnet collision under concurrent Harbor runs (`-n 8`).
- **Fixture tracking in `harbor-datasets`**: Because `harbor-datasets` root `.gitignore` ignores `*.env`, `*.bin`, `*.zip`, `*.tar`, `*.tar.gz`, `*.log`, and `**/dist/**`, `datasets/twinenv-bench/.gitignore` includes scoped negations so all task workspace/judge/setup fixtures remain tracked.

## Installation / Prerequisites

- Docker Engine with Docker Compose v2 (`docker compose`) and Linux kernel support for loop mounts (used by 1 `ext4` casefold task).
- Python `>= 3.11` and [`uv`](https://docs.astral.sh/uv/) for generating tasks (`uv run twinenv-bench ...`).
- Harbor CLI (`harbor >= 0.26.0`, e.g., `uv tool install harbor`).
- Network access to `ghcr.io` on first run to pull the 7 anonymous public base/sidecar images (zero Docker login required).
- For `TwinEnvParityAgent`: set `LLMGATEWAY_API_KEY` (or `OPENAI_API_KEY`) and `LLMGATEWAY_API_URL` (or `OPENAI_BASE_URL`).

## Troubleshooting

- **Docker permission / rootfs mount errors on `fs-casefold` (`--privileged`)**: Ensure the Docker daemon permits privileged containers (required by `E1.1-01-casefold-profile-export` to mount its `ext4` casefold loopback filesystem).
- **`TwinEnvParityAgent` import error**: Pass `PYTHONPATH=src/twinenv-bench/src` when invoking `harbor run -a twinenv_bench.agent:TwinEnvParityAgent`, or install the adapter package into the Harbor Python environment.
- **Offline / local image builds**: If running in an air-gapped environment without `ghcr.io` access, build the local images via `build_images.sh` in `TraceLite-AI/TwinEnv-Bench` and regenerate with `TWINENV_USE_LOCAL_IMAGES=1`.

## Citation

```bibtex
@misc{tracelite2026twinenvbench,
  title        = {TwinEnv-Bench: Counterfactual OS Environment Adaptation Benchmark for Coding Agents},
  author       = {{TraceLite AI}},
  year         = {2026},
  howpublished = {\url{https://github.com/TraceLite-AI/TwinEnv-Bench}},
  note         = {Open-93 Verified (186 paired base/target Harbor tasks)}
}
```

## Authors & Contributions

- **TraceLite AI** (`contact@tracelite.ai`) — Original benchmark author, Harbor adapter implementation, `TwinEnvParityAgent` parity loop, prebuilt GHCR images, and parity/generalization verification.
