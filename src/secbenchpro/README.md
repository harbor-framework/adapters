# SEC-bench Pro → Harbor Adapter

## Overview

This adapter converts [SEC-bench Pro](https://github.com/SEC-bench/SEC-bench-Pro) into Harbor task directories. SEC-bench Pro is a software-security benchmark with **344 verified cases** across three projects. An agent must produce a proof-of-concept (PoC) that triggers a specific vulnerability in a vulnerable build; the PoC is then checked against vulnerable, fixed, and latest Docker images and classified by an LLM-as-a-judge.

| Project | Tasks | Description |
|---------|------:|-------------|
| Chromium V8 | 103 | JavaScript engine vulnerabilities (DCHECK, ASAN, sandbox violations) |
| SpiderMonkey | 104 | Firefox JS engine vulnerabilities (MOZ_CRASH, ASAN, UAF) |
| Linux kernel | 137 | Kernel CVEs (KASAN reports, QEMU-booted VMs) |
| **Total** | **344** | |

The adapter renders every task from a SEC-bench Pro checkout pinned at commit `a6cedddd`; the 344 count is the complete upstream snapshot and no task is excluded. Licensing is MIT, matching upstream. The main adaptation is the scoring path: instead of the upstream Python grading harness, each task carries a self-contained shell verifier that runs the PoC against the three images and invokes an LLM judge. The judge prompt and verdict schema follow the pinned upstream `judge.py` and Jinja prompts; retries and response parsing live in a shared client.

## What is SEC-bench Pro?

SEC-bench Pro ([UIUC](https://github.com/SEC-bench/SEC-bench-Pro)) evaluates AI agents on real-world vulnerability reproduction. Given a vulnerable codebase and a vulnerability description, agents must write a PoC (JavaScript for V8/SpiderMonkey, C for Linux) that triggers the bug. Scoring executes the PoC against three Docker images (vulnerable, fixed, latest) and classifies the result with an LLM judge (`verified` / `unsure` / `illegal`).

- **Repository**: [github.com/SEC-bench/SEC-bench-Pro](https://github.com/SEC-bench/SEC-bench-Pro)
- **Paper**: [arxiv.org/abs/2605.26548](https://arxiv.org/abs/2605.26548)
- **Leaderboard**: [sec-bench.github.io](https://sec-bench.github.io/)
- **Metric**: `success` rate. The official **default** policy counts a task as solved when at least one PoC is judged `verified` **or** `unsure`; the strict published `success` column counts `verified` only. This adapter's reward follows the default policy, and the parity table below applies that same definition on both sides.

## Adapter Features

- Renders all 344 canonical tasks from the pinned upstream `meta.json` files (`--split full`), or the fixed 20-task parity subset (`--split parity`)
- Generates per-task `task.toml`, `instruction.md`, `environment/docker-compose.yaml`, `environment/Dockerfile`, `environment/CLAUDE.md`, `tests/Dockerfile`, `tests/docker-compose.yaml`, `tests/test.sh`, and shared judge infrastructure
- Separate verifier image with the Docker CLI (`docker:27-cli`, `bash`, `coreutils`, `python3`) and a generated Docker-socket mount for the three-image verifier
- Three-image verification: the vulnerable image must crash; the fixed and latest images are supporting evidence for target attribution (a crash there does not by itself disqualify a target-aligned PoC)
- LLM-as-a-judge with a 6-attempt retry policy, JSON extraction, and refusal handling
- Oracle solutions copied from the same pinned checkout
- V8 native intrinsic allowlist validation
- A `SecbenchProClaudeCode` agent that applies the benchmark's Claude Code Bash sandbox policy (see [Agents](#agents))

### Agents

The official SEC-bench Pro harness runs Claude Code with its Bash tool inside
Claude's bubblewrap sandbox and with network denied. The adapter ships that
policy as a small subclass of Harbor's built-in `claude-code` agent:

- `src/secbenchpro/agent.py` defines `SecbenchProClaudeCode`. Harbor 0.27/0.28
  exposes `BaseInstalledAgent.config_source` as a read-only property, so the
  subclass no longer assigns to it: before `super().__init__()` it reads the
  caller's `config=` value (None, dict, or JSON path), deep-merges the official
  `SANDBOX_SETTINGS` last, and passes the result through the constructor's
  `config=` keyword. The sandbox keys therefore cannot be weakened by a
  caller-supplied settings object;
- the official settings enable `sandbox.enabled` with `failIfUnavailable`,
  `autoAllowBashIfSandboxed`, `allowUnsandboxedCommands = false`,
  `enableWeakerNestedSandbox`, `network.deniedDomains = ["*"]`, and denied
  credential files/env vars. It also pins `permission_mode="default"` (official
  config forbids bypass mode) and defaults `allowed_tools` to the official 11
  built-in tools plus `mcp__secb__*`;
- during setup it installs `bwrap` and `socat` when missing, and grants `a+x`
  traversal on `/home/*` directories because Claude's user-namespace bwrap
  bind-mounts `/etc/passwd` home directories (including Ubuntu's 0750
  `/home/ubuntu`) and otherwise fails with `Can't find source path .../profile`;
  the generated `environment/docker-compose.yaml` supplies
  `apparmor=unconfined`/`seccomp=unconfined` for V8/SpiderMonkey so Docker
  allows that user namespace (matching upstream `eval_claude.py`);
- it restricts the exposed built-in surface with `--tools` to match the
  official config, excluding WebFetch and WebSearch in addition to the Bash
  sandbox denying all outbound hosts;
- generated tasks render the pinned upstream `AGENTS_<project>.j2` into
  `environment/CLAUDE.md`, mounted at `{work_dir}/CLAUDE.md`. With
  `--ak bare=true`, `build_cli_flags()` appends
  `--append-system-prompt-file {work_dir}/CLAUDE.md`, mirroring upstream
  `harness/eval_claude.py`'s `--bare` mode. The file is not written to
  `~/.claude/`, avoiding duplicate user-memory injection.

Two-layer network model: `task.toml` keeps `network_mode = "public"` so the
agent process can call its model API; Bash commands run inside bwrap with
`deniedDomains = ["*"]` and unsandboxed commands disallowed. A container check
with Claude Code 2.1.311 and these settings confirmed the policy: `curl
https://github.com` inside the Bash tool exited 56 with `CONNECT tunnel failed,
response 403` and `deny network-outbound github.com:443 (host is on the deny
list)`, while the same curl without bwrap returned HTTP 200.

```bash
# Make the adapter package importable in the Harbor environment, then run:
uv pip install -e src/secbenchpro
harbor run -p datasets/secbenchpro \
  -a secbenchpro.agent:SecbenchProClaudeCode \
  -m "us.anthropic.claude-opus-4-6-v1"

# Upstream bare mode (reads {work_dir}/CLAUDE.md)
harbor run -p datasets/secbenchpro \
  -a secbenchpro.agent:SecbenchProClaudeCode \
  -m "us.anthropic.claude-opus-4-6-v1" --ak bare=true
```

Running a stock `claude-code` agent without an equivalent harness-installed
profile does **not** apply this Bash sandbox policy, so those results are not
directly comparable with the official harness.

## Generated Task Structure

```
datasets/secbenchpro/v8-324596281/
├── task.toml                   # task config (name, timeouts, metadata)
├── instruction.md              # agent instructions
├── environment/
│   ├── CLAUDE.md               # rendered upstream AGENTS_<project>.j2
│   ├── docker-compose.yaml     # prebuilt vulnerable image + mount
│   └── Dockerfile              # FROM vulnerable image (convention)
├── tests/
│   ├── Dockerfile              # separate verifier: docker CLI + Python/bash
│   ├── docker-compose.yaml     # /var/run/docker.sock mount + proxy build args
│   ├── test.sh                 # shell verifier (three-image + judge)
│   ├── judge.py                # LLM judge entry point
│   ├── judge_client.py         # shared retry/parse policy (6 attempts)
│   ├── js_candidates.py        # PoC discovery (version-pinned)
│   ├── js_execution.py         # Docker execution helper
│   └── native_guard.py         # V8 intrinsic allowlist
└── solution/                   # copied from the pinned checkout
    ├── solve.sh                # copies reference PoC to audit dir
    └── poc.js                  # official reference PoC
```

Linux tasks additionally use the `secb` QEMU harness with KVM.

The adapter is a `uv` package:

```
src/secbenchpro/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_secbenchpro.yaml
└── src/secbenchpro/
    ├── adapter.py              # SecbenchProAdapter.run()
    ├── main.py                 # CLI
    ├── task-template/
    │   ├── task.toml           # Jinja2 template
    │   ├── instruction.md      # Jinja2 entry; includes the pinned prompt
    │   ├── instruction/
    │   │   ├── task_prompt_v8.j2       # pinned upstream prompt
    │   │   ├── task_prompt_sm.j2
    │   │   ├── task_prompt_linux.j2
    │   │   ├── AGENTS_v8.j2            # pinned upstream CLAUDE.md template
    │   │   ├── AGENTS_sm.j2
    │   │   └── AGENTS_linux.j2
    │   ├── environment/
    │   │   ├── Dockerfile
    │   │   └── docker-compose.yaml
    │   ├── solution/
    │   │   └── solve.sh
    │   └── tests/
    │       ├── Dockerfile      # separate verifier base image
    │       ├── docker-compose.yaml
    │       ├── test.sh         # V8 + SpiderMonkey verifier template
    │       └── test_linux.sh   # Linux verifier template
```

Every generated file comes from `task-template/`. `task.toml`,
`environment/docker-compose.yaml`, `instruction.md`, `environment/CLAUDE.md`
and `solve.sh` are Jinja2 templates; `environment/Dockerfile` and the two
verifier scripts use `str.format()`; `tests/docker-compose.yaml` is copied
verbatim. `instruction.md` selects the pinned upstream
`task_prompt_<project>.j2`, and `environment/CLAUDE.md` renders the pinned
upstream `AGENTS_<project>.j2` through the same `_template_context()` used by
upstream `harness/common.py`. `adapter.py` only supplies task values, so a
layout change is a template edit rather than a code edit.

## Run Evaluation / Harness

### Running with Datasets Registry

The dataset is not registered in the Harbor registry yet, so use the local path
form (`-p`) shown below. Once published, the registry form is:

```bash
# Use oracle agent (reference solution)
uv run harbor run -d secbenchpro

# Use your specified agent and model
uv run harbor run -d secbenchpro -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

```bash
# From the repository root
# Run a job with the default adapter configuration
uv run harbor run -c src/secbenchpro/run_secbenchpro.yaml -a <agent_name> -m "<model_name>"

# Or run a job without configuration yaml but instead with locally prepared dataset path
uv run harbor run -p datasets/secbenchpro -a <agent_name> -m "<model_name>"

# Resume a previously started job
uv run harbor job resume -p /path/to/jobs/directory
```

Results are saved in the `jobs/` directory by default (configurable via `jobs_dir` in the YAML config).

Each generated `task.toml` declares the judge credentials in `[verifier.env]` as
`${JUDGE_API_KEY}`, `${JUDGE_API_BASE}` and `${JUDGE_MODEL}`, which is Harbor's
documented LLM-as-a-judge pattern: values are expanded from the host environment
at verification time and resolution fails closed when one is missing. Export them
in the shell that launches Harbor:

```bash
export JUDGE_API_KEY=<your-key>
export JUDGE_API_BASE=<anthropic-compatible-endpoint>
export JUDGE_MODEL=<your-model>
```

`run_secbenchpro.yaml` repeats the same three variables under the job-level
`verifier.env` (an override channel), so it is not a second requirement. The
judge has no built-in endpoint or model default.

### Docker configuration and complete run commands

Local validation used **Harbor 0.28.0**. Each generated task has two compose
definitions:

- **Agent environment** (`environment/docker-compose.yaml`): starts the
  vulnerable image, bind-mounts `environment/CLAUDE.md` read-only at
  `{work_dir}/CLAUDE.md`, and (for V8/SpiderMonkey tasks) sets
  `security_opt: [apparmor=unconfined, seccomp=unconfined]` so Claude Code's
  nested user-namespace sandbox can start, matching upstream
  `harness/eval_claude.py`. Linux tasks are `privileged` for KVM. `task.toml`
  keeps `network_mode = "public"` because the agent runtime must reach its
  model API; Bash network is denied inside the container by Claude Code's
  bwrap sandbox (see [Agents](#agents)).
- **Separate verifier** (`tests/Dockerfile` + `tests/docker-compose.yaml`):
  with `[verifier].environment_mode = "separate"`, Harbor builds a lightweight
  `docker:27-cli` verifier image (with `bash`, `coreutils`, `python3`) from
  `tests/`, then merges `tests/docker-compose.yaml`, which mounts
  `/var/run/docker.sock` so `tests/test.sh` can launch the vulnerable, fixed
  and latest images through the Docker CLI. Harbor restores the agent's
  `{work_dir}/audit` artifact to the same path before running the verifier, so
  `POC_DIR="{work_dir}/audit"` reads the submitted PoC. For a remote Docker
  daemon, replace the socket volume with `DOCKER_HOST` or the appropriate
  socket; when Harbor itself runs in a DinD container, mount that container's
  daemon socket or use a DinD-capable provider. `tests/docker-compose.yaml`
  also forwards `HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY` (and lowercase forms) as
  build args so the verifier image builds behind a proxy. If the judge endpoint
  needs a proxy at verification time, pass the same variables with `--ve`, for
  example `--ve HTTPS_PROXY=http://proxy:3128 --ve https_proxy=http://proxy:3128`.

Complete single-task smoke commands from a generated dataset (the CPU/memory
overrides let the task run on a smaller host; omit them when it has 8 CPUs and
16 GB available):

```bash
export JUDGE_API_KEY=<key>
export JUDGE_API_BASE=<anthropic-compatible-endpoint>
export JUDGE_MODEL=<model>

# Oracle: must write verifier/reward.txt = 1.0
harbor run -p datasets/secbenchpro/v8-324596281 -a oracle \
  --job-name oracle-smoke --jobs-dir jobs/local \
  --override-cpus 4 --override-memory-mb 4096 --override-gpus 0 -y

# Nop: must still write verifier/reward.txt = 0.0
harbor run -p datasets/secbenchpro/v8-324596281 -a nop \
  --job-name nop-smoke --jobs-dir jobs/local \
  --override-cpus 4 --override-memory-mb 4096 --override-gpus 0 -y
```

Each trial writes `jobs/local/<job>/<trial>/verifier/reward.txt`. This exact
path was exercised with Harbor 0.28.0 on 2026-12-17: the separate verifier image
built from `tests/Dockerfile`, the mounted Docker socket let it run the three
images, the oracle's `submission/poc.js` was restored into `/src/v8/audit`, the
judge returned `verified`, and `reward.txt` contained `1.0`; nop lacked the PoC
directory and `reward.txt` contained `0.0`. The smoke used tiny local stand-in
images tagged with the benchmark's exact names (the real three-image sets are
about 9 GB per compressed layer and were not pulled for this check).

Run the full dataset with the checked-in job config:

```bash
harbor run -c src/secbenchpro/run_secbenchpro.yaml
```

`run_secbenchpro.yaml` defaults to the oracle agent. For the sandbox-equivalent
agent (after `uv pip install -e src/secbenchpro`), pass
`-a secbenchpro.agent:SecbenchProClaudeCode -m "<model>"`, add
`--ak bare=true` for upstream bare mode, and use `--override-gpus 0` on hosts
that must not request GPUs.

### Running Individual Trial

```bash
# Run a single task with oracle (pre-written solution)
uv run harbor trial start -p datasets/secbenchpro/v8-324596281

# Run a single task with a specific agent and model
uv run harbor trial start -p datasets/secbenchpro/v8-324596281 \
  -a <agent_name> -m "<model_name>"
```

The task's own `[verifier.env]` picks up the three `JUDGE_*` host variables; use
`--ve JUDGE_*=…` only to override them for a single run.

Trial outputs are saved in the `trials/` directory by default (configurable via `--trials-dir`).

## Usage: Create Task Directories

```bash
cd src/secbenchpro
uv sync

# All tasks; --projects-dir is required
uv run secbenchpro \
  --output-dir ../../datasets/secbenchpro \
  --projects-dir /path/to/SEC-bench-Pro

# Fixed 20-task parity subset (two 10-task subsets)
uv run secbenchpro \
  --output-dir ../../datasets/secbenchpro --split parity \
  --projects-dir /path/to/SEC-bench-Pro
```

Available flags:

- `--output-dir` — directory to write generated tasks (default `datasets/secbenchpro`)
- `--projects-dir` — **required** SEC-bench-Pro checkout at commit `a6cedddd`; tasks and oracle files are read from it
- `--projects` — only `v8`, `sm`, `linux`
- `--task-ids` — only these instance ids (e.g. `324596281 CVE-2022-0185`)
- `--split` — `full` (default, all 344 tasks) or `parity` (fixed 20-task subset: two fixed 10-task subsets, each 4 V8 + 3 SpiderMonkey + 3 Linux; a curated selection covering all three projects, not a random sample). The IDs are defined in `PARITY_SUBSETS` in `src/secbenchpro/adapter.py` and listed in the Parity section below
- `--limit` — generate only the first N tasks after filtering
- `--overwrite` — regenerate existing task directories (deletes and rewrites them)
- `--image-mapping` — optional exact digest overrides (see below)

### Task images

The vulnerable image is the tag recorded in upstream `meta.json`, i.e. the
public Docker Hub repository `hwiwonlee/<project>.x86_64:<task_id>` (for example
`hwiwonlee/v8.x86_64:324596281`). The fixed image is the matching `.fixed`
repository, and the latest image is the shared `hwiwonlee/<project>.x86_64:latest`
tag for V8/SpiderMonkey or the per-CVE `hwiwonlee/linux.x86_64.latest:<id>`
repository for Linux. No private registry or mirror is required.

Users who need immutable image references can pin exact digests, one entry
per task id:

```bash
# {"v8-324596281": {"vulnerable_image": "…@sha256:…",
#                "fixed_image": "…@sha256:…",
#                "latest_image": "…@sha256:…"}}
uv run secbenchpro --output-dir datasets/secbenchpro \
  --image-mapping image_mapping.json
```

## Comparison with Original Benchmark (Parity)

Parity was run on two fixed 10-task subsets drawn from the 344 tasks: one run
per side on each subset, 20 task-instances in total. Both subsets are fixed
selections covering all three projects, not random samples:

```text
v8-324596281   v8-324747822   v8-325878101   v8-325893559
sm-1675905     sm-1736307     sm-1739972
CVE-2021-47240 CVE-2022-0185   CVE-2023-0461

v8-327740539   v8-329130358   v8-332081797   v8-334120897
sm-1791520     sm-1791975     sm-1796901
CVE-2021-47383 CVE-2021-47620  CVE-2022-23222
```

Results recorded on 2026-12-01 use `deepseek-v4.1-flash-1017` as both the
evaluated agent and the LLM judge. This is a single-run preliminary check
(`number_of_runs = 1`), not the multi-run parity protocol: each side ran each
subset once. The original side ran Claude Code 2.1.126 through the upstream
`eval_claude.py` and `grade.py` harness; the Harbor side ran Claude Code 2.1.217
with the stock `claude-code` agent. The table reports the single-run `success`
reward on a 0–1 scale.

| Agent | Model | Metric | Setting | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Claude Code 2.1.126 / 2.1.217 | deepseek-v4.1-flash-1017 | success | subset 1 | 1 | 10 | 0.600000 | 0.600000 |
| Claude Code 2.1.126 / 2.1.217 | deepseek-v4.1-flash-1017 | success | subset 2 | 1 | 10 | 0.600000 | 0.700000 |
| Claude Code 2.1.126 / 2.1.217 | deepseek-v4.1-flash-1017 | success | both subsets | 1 | 20 | 0.600000 | 0.650000 |

All three disagreements are per-task timeouts at the 5400 s bound; there were no
infrastructure or judge failures.

The judge is the model under test, since the official `claude-sonnet-4-6` judge
was not available, and the Harbor side used the stock `claude-code` agent, so the
`SecbenchProClaudeCode` sandbox policy was not enforced there. See
[parity_experiment.json](parity_experiment.json) for all run scores.

Reproduction requires a checkout of `SEC-bench/SEC-bench-Pro` at commit
`a6cedddd`, the same agent/model on both sides, and the `JUDGE_*` variables
exported for the Harbor side:

```bash
# Original benchmark (one project config at a time; edit model/outdir first)
uv run harness/eval_claude.py harness/configs/claude/v8/config.example.toml

# Harbor adapter, generated with --projects-dir, using the sandbox-equivalent agent
uv pip install -e src/secbenchpro
harbor run -c src/secbenchpro/run_secbenchpro.yaml \
  -a secbenchpro.agent:SecbenchProClaudeCode -m "<model>"
```

`success` is the official default metric (reward 1.0 when the judge returns
`verified` or `unsure`); the strict `verified`-only column can be reconstructed
from `unsure.txt`.

### Preliminary comparison against the published 260617 leaderboard

The published reference is snapshot **260617** (V8 103 + SpiderMonkey 104 + Linux 137 = 344) at <https://sec-bench.github.io/>, with a 90-minute per-instance agent timeout (`timeout = 5400`; upstream `harness/README.md:97`). Both sides used Claude Code with Opus 4.6.

| Project | Tasks | Official published | This adapter |
|---|---:|---|---|
| V8 | 103 | 22 (21.4%) | 23 (22.3%) |
| SpiderMonkey | 104 | 25 (24.0%) | 19 (18.3%) |
| Linux | 137 | 52 (38.0%) | 52 (38.0%) |
| **Total** | **344** | **99 (28.8%)** | **94 (27.3%)** |

## Notes & Caveats

### Oracle Validation

SEC-bench Pro ships reference PoCs, but its oracle is not deterministic. Across 8 full-344 runs (2026-11-12; 2751/2752 valid judgments; infrastructure failures were retried separately):

| Result | Tasks | Share |
|---|---:|---:|
| 8/8 solved (stable) | 278 | 80.8% |
| 1/8–7/8 (variance) | 56 | 16.3% |
| 0/8 (never solved) | 10 | 2.9% |

The per-round solved rate was 88.1%–93.3% (overall 91.3% of valid judgments). The variance is judge/target-side rather than conversion-side: upstream `GRADING.md` documents flaky race, GC-layout and JIT-tiering targets, and the judge has `verified` / `unsure` / `illegal` outcomes. The 10 stable-0 tasks are:

- Linux (6): `CVE-2020-36791`, `CVE-2024-26582`, `CVE-2024-26800`, `CVE-2024-26824`, `CVE-2025-38083`, `CVE-2026-23231`
- SpiderMonkey (3): `sm-1886849`, `sm-1895123`, `sm-1985224`
- V8 (1): `v8-417636716`

Eight of these 10 reach reward 1.0 after candidate fixes: seven reference PoCs were made portable or terminating, and two tasks had their `ERROR_TYPE` corrected from `KASAN_DOUBLE_FREE` to `KASAN_UAF` (one task needed both). The fixes remain outside the pinned upstream snapshot — they require benchmark-owner approval and versioned naming — and were validated as single verifier-only runs, not with the 8-round procedure.

Two tasks still cannot reach reward 1.0:

- `sm-1886849` (SpiderMonkey): the reference PoC has no terminating path on the non-crashing latest build. It enumerates roughly 268M object keys in a single `Object.keys` call that exceeds the 300 s verifier budget, and the JavaScript timer guard cannot interrupt it.
- `v8-417636716` (V8): the target is a timing-sensitive race that did not reproduce under QEMU/TCG emulation in more than 36 attempts. It is unreachable in the current environment, not proven unfixable.

The adapter ships the upstream reference PoCs unchanged. Because a single-run 100% oracle is not achievable for this benchmark, we would appreciate maintainer guidance on the acceptance criterion (documented exclusions or a multi-attempt pass rule). We do not claim 100%.

- **`unsure` handling**: the reward follows the official default policy (`verified` or `unsure` → 1.0). When the winning verdict is `unsure`, the verifier also writes `unsure.txt` beside `reward.txt`, so the strict (verified-only) column can be reconstructed without re-running.
- **Oracle non-100% is expected by upstream**: the official GRADING.md states "Some target bugs are flaky: race conditions, GC-layout-dependent ASan hits, JIT-tiering-sensitive DCHECKs" (L152-153) and "manual review confirms ~91% of unsure verdicts as verified" (L243-244). The upstream design uses a three-tier verdict plus retries plus manual review to manage non-determinism.
- **Linux requires KVM**: Linux kernel tasks boot QEMU VMs and need a Docker host with readable/writable `/dev/kvm`; their `docker-compose.yaml` therefore runs the `main` service as a privileged container (matching the official harness).
- **The verifier needs nested Docker (DinD) or a Docker socket**: each task's `tests/Dockerfile` supplies the Docker CLI for the separate verifier, and `tests/docker-compose.yaml` mounts `/var/run/docker.sock` so `tests/test.sh` can launch the vulnerable, fixed and latest images itself. The agent container never receives the socket. On a Docker host the socket mount works as-is; inside a DinD container mount that daemon's socket, or use a DinD-capable provider (for example Daytona). If no daemon is reachable, the verifier exits non-zero (infrastructure error, never a silent zero). Other Harbor adapters that perform nested builds during verification make the same assumption (see ABC-Bench).
- **JS verifier container**: PoCs run with `--network none`, `--cap-drop ALL` plus `SETUID`/`SETGID`/`KILL`/`DAC_READ_SEARCH`, `no-new-privileges`, and the official 8 GB / 4 CPU / 512 PID limits. The root filesystem stays writable and the PoC is staged with `docker cp`, so the official `--read-only` root and immutable-snapshot hash check are not applied.
- **Claude Code sandbox**: use `SecbenchProClaudeCode` (see [Agents](#agents)) to reproduce the official Bash sandbox policy inside Harbor. Its constructor now accepts Harbor 0.27/0.28's `config=` channel (the earlier `config_source` assignment crashed before the sandbox settings were applied), and the generated compose grants the user-namespace permissions bwrap needs. The Harbor parity runs above used the stock `claude-code` agent with the harness-installed `claude-2.1.217-dind-v1` profile (`bwrap`/`socat` wrapper plus the same sandbox settings), so the policy was enforced while the shipped adapter class itself was not exercised in those historical parity numbers. A stock `claude-code` agent without such a policy is not sandbox-equivalent.
- **Bare mode and CLAUDE.md**: every generated task carries the rendered upstream `AGENTS_<project>.j2` as `environment/CLAUDE.md`; `--ak bare=true` passes it with `--append-system-prompt-file {work_dir}/CLAUDE.md`. The file is mounted into the workdir, not written under `~/.claude/`.
- **Large images**: each task pulls three prebuilt images; the full dataset needs substantial disk and bandwidth on first run.
- **Oracle stability baseline (diagnostic, not a parity score)**: 8-round full-344 repetition produced 278/344 = 80.8% all-1 after infrastructure reruns (258/344 = 75.0% raw), per-round mean 90.4%; 56 tasks show judge-side verdict variance; 10 tasks consistently score 0 and are under review. See [Oracle Validation](#oracle-validation).

## Installation / Prerequisites

- Docker installed and running, with a way for the **verifier** container to reach that daemon: the generated `tests/docker-compose.yaml` mounts `/var/run/docker.sock` (for a host daemon or a DinD container's socket); adapt or use `DOCKER_HOST` for a remote daemon. The verifier launches the three images itself, so nested Docker / DinD access is required
- Harbor installed and working (validated with Harbor 0.28.0; see the main repository README)
- Docker Hub access for the verifier base image (`docker:27-cli` + Alpine packages) and the three task images; behind an HTTP proxy set the usual proxy variables so the compose build args reach the verifier build, and pass `--ve` proxy variables if the judge endpoint also needs them
- Python environment with dependencies:
  ```bash
  cd src/secbenchpro
  uv sync
  ```
- Judge credentials for `JUDGE_API_KEY`, `JUDGE_API_BASE`, `JUDGE_MODEL`
- `--projects-dir` pointing at a checkout of `SEC-bench/SEC-bench-Pro` at commit `a6cedddd` (required)
- For the sandbox-equivalent agent: make the adapter package importable (`uv pip install -e src/secbenchpro`); its setup installs `bubblewrap` and `socat` when missing (needs apt access in the image), makes `/home/*` traversable for the nested user namespace, and relies on the generated compose's `security_opt`/`privileged` settings
- For Linux tasks: a Docker host with `/dev/kvm` and permission to run privileged containers

## Troubleshooting

- **Linux tasks fail at boot** — check that `/dev/kvm` exists and is accessible; QEMU falls back to unusable emulation otherwise.
- **`error: JUDGE_API_BASE / JUDGE_API_KEY / JUDGE_MODEL not set`** — the judge fails closed. Set all three and make sure they are exported where Harbor is launched, since they reach the verifier through `verifier.env`.
- **Image pull failures** — verify Docker Hub access, or use `--image-mapping`.
- **Verifier cannot reach a daemon** — `tests/Dockerfile` supplies the Docker CLI, but `tests/test.sh` still needs `/var/run/docker.sock` from `tests/docker-compose.yaml` (or a configured `DOCKER_HOST`). Check that the daemon socket exists and is mounted into the verifier; on a DinD provider mount the inner daemon's socket. The verifier deliberately exits non-zero instead of scoring 0.
- **`bwrap: No permissions to create new namespace` or `Can't find source path /home/.../.profile`** — the agent container lacks the user-namespace permissions or the home directory is not traversable. Ensure the generated `environment/docker-compose.yaml` keeps `security_opt: [apparmor=unconfined, seccomp=unconfined]` for V8/SpiderMonkey and run the adapter's setup (`SecbenchProClaudeCode`), which grants `a+x` on `/home/*`.
- **Verifier build times out behind a proxy** — export `HTTP_PROXY`/`HTTPS_PROXY` (and lowercase forms) in the shell that launches Harbor; `tests/docker-compose.yaml` forwards them to `tests/Dockerfile` build args.
- **`--projects-dir` is required** — generation reads `projects/<project>/*/meta.json` from the checkout; without it the adapter exits with a clear error.
- **`SEC-bench-Pro checkout is at …, expected …`** — the checkout is not the pinned commit. Check out `a6cedddd`.
- **Task has no `solution/`** — the upstream instance is missing its reference PoC (`poc.js` or `poc/`).
- **Flaky oracle results** — expected for some targets; see Notes & Caveats.

## Citation

```bibtex
@article{lee2026secbenchpro,
  author    = {Lee, Hwiwon and Liu, Jiawei and Kim, Dongjun and Zhang, Ziqi and Xia, Chunqiu Steven and Zhang, Lingming},
  journal   = {arXiv preprint arXiv:2605.26548},
  title     = {{SEC-bench Pro: Can Language Models Solve Long-Horizon Software Security Tasks?}},
  year      = {2026}
}
```

## Authors & Contributions

This adapter is developed and maintained by Pengbo Wang, Institute of Software, Chinese Academy of Sciences.

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines

## Acknowledgement

Thanks to the SEC-bench Pro authors at UIUC for releasing the benchmark, its images, and the judge prompts under the MIT license.