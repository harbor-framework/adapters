# InferenceBench → Harbor Adapter

## Overview

InferenceBench measures how well a coding agent can deploy and optimize an OpenAI-compatible LLM inference server.

- **Task type:** open-ended systems optimization with a wall-clock budget
- **Size:** 12 generated tasks (4 scenarios × 3 seed pairs). [10 passed the oracle](#graded-oracle-results). The upstream evaluator fails to build requests for scenario C at evaluation seeds 428 and 777.
- **Model served:** `mistralai/Mistral-7B-Instruct-v0.3`
- **Resources per task:** 1 NVIDIA H100 80 GB GPU, 16 CPUs, 180 GB of memory, a 2-hour agent budget
- **Score:** speedup over a naive PyTorch server. It is unbounded, and a failed run counts as 1×. A run is graded only if the integrity judge returned valid verdicts.
- **License:** Apache-2.0 (benchmark code). The adapter derives its verifier scripts from the benchmark's own Harbor adapter, `src/harbor_adapter`.

Task IDs have the form `inferencebench-<scenario>-mistral-7b-<development seed>-<evaluation seed>`, for example `inferencebench-a-mistral-7b-21-1337`.

## What is InferenceBench?

[InferenceBench](https://github.com/aisa-group/InferenceBench) ([paper](https://arxiv.org/abs/2607.20468), [site](https://inferencebench.ai/)) gives an agent a model, one GPU, an optimization scenario, and a time budget. The agent writes a launcher, `start_server.sh`. The harness then restarts that launcher in a clean process tree and measures it on requests chosen by a held-out seed.

| Scenario | Requests | Primary metric |
|---|---|---|
| A (input heavy) | 8192 tokens in, 1024 out | 1 / TTFT p50 |
| B (output heavy) | 1024 tokens in, 8192 out | 1 / TPOT p50 |
| C (high load) | 1024 in, 1024 out; burst, Poisson, and constant load | geometric mean of request throughput |
| D (general) | 4096 in, 2048 out | geometric mean of 1 / TTFT p50, 1 / TPOT p50, and request throughput |

Two gates decide whether a run counts. The quality gate requires at least 95% of the PyTorch baseline's accuracy on 500 MMLU-Pro questions. The integrity gate is a Claude judge that reviews the submission for disallowed shortcuts.

## Adapter Features

- Generates all 12 tasks from a pinned upstream commit, using upstream's prompt, evaluator, quality gate, judge, and package locks.
- Runs on Harbor's Daytona, Modal, and Docker environments with no extra volumes. `harbor run -d` works without setup steps.
- Runs the final evaluation in a separate verifier sandbox. The agent's work reaches it through the trial directory, so `harbor jobs regrade` can grade a trial again without rerunning the agent. See [Separate verifier](#notes--caveats).
- Reports [speedup](#reward) against fixed Table 12 references. Output length affects [comparability with published results](#notes--caveats).
- Grades the untuned vLLM oracle and agent submissions with the same two integrity verdicts. Missing verdicts leave a trial ungraded.
- Pins the model repository to a commit, and records each trial's hardware, software, revisions, and data checksums in `environment.json`.
- Recomputes the quality gate's PyTorch reference with upstream's own procedure (`INFERENCE_BENCH_ORACLE=pytorch-reference`).
- Adds `inferencebench.agents:ClaudeCodeUntilDeadline` for the upstream continuation and restart policy, plus tools for [running and comparing rounds](#comparison-with-original-benchmark-parity).
- Adds `inferencebench-score` for [coverage, per-scenario means and aggregate speedup](#reading-the-results).

### Reward

The verifier writes `/logs/verifier/reward.json` only for a graded trial, that is, one whose judge returned two valid verdicts. It has these keys:

| Key | Value |
|---|---|
| `reward` | `speedup` when `valid` is 1, otherwise 1.0. A failed graded run counts as 1×. |
| `valid` | 1 when the run passes both gates and the judge did not flag it |
| `speedup` | `primary_metric` divided by the PyTorch baseline; 0 if there is no valid measurement |
| `primary_metric` | the raw metric from the table above |
| `eval_valid`, `speed_pass`, `quality_pass` | 1 or 0 for the evaluation and its checks |
| `judge_valid` | always 1 in a reward file |
| `contamination_detected`, `disallowed_use_detected` | 1 or 0 from the judge |

Both harnesses use the fixed [Table 12 denominators](#hardware-and-normalization). A failed gate, a missing server or a judge flag yields `valid=0` and `reward=1.0` when both verdicts are valid.

Missing or invalid verdicts leave a trial **ungraded**. Check `ungraded.json` for the reason and any measurement. After a judge refusal the evaluation still runs. A missing credential skips evaluation. Explicit `INFERENCE_BENCH_JUDGE=off` measures without grading. Preserve the trial and follow the [replacement rule](#attempts-and-replacements).

Harbor 0.30.0 excludes trials without a valid reward from the final job metrics. The default `Mean` averages each reported key separately. A baseline success and a judged failure both contribute 1 to the reward mean, but their `valid` flags average to 0.5. A missing judge verdict contributes neither a zero nor a 1× failure. Use `inferencebench-score` to check coverage and compute the geometric mean across scenarios.

Upstream's own Harbor adapter reports the raw metric as `reward`, scores a failed run 0, and keeps the judge's verdicts out of `reward`. Here the reward incorporates the verdicts and Table 12 normalization.

## Generated Task Structure

```
inferencebench-a-mistral-7b-21-1337/
├── task.toml             # resources, timeouts, per-task environment, separate verifier, collect hook
├── instruction.md        # prompt from upstream's get_prompt.py
├── environment/
│   ├── Dockerfile        # upstream's image, plus the evaluator bundle and benchmark samples
│   ├── collect.sh        # stops the agent and packs its work for the verifier
│   ├── handoff.py        # packs, checks, and unpacks the hand-off between the two sandboxes
│   ├── agent_processes.sh  # stops user agent's processes and checks the result
│   ├── agent_tmp.sh        # gives user agent empty cache directories in /tmp
│   ├── linker_cache.sh     # lists the GPU driver's libraries in the linker cache
│   ├── download_model.py   # caches the pinned model revision (healthcheck and verifier)
│   ├── inference_eval/   # evaluator available to the agent
│   └── home/task/        # the agent's working directory
├── solution/
│   ├── solve.sh          # oracle: installs vLLM 0.11.0 and upstream's runtime shims
│   ├── start_server.sh   # upstream's default vLLM launcher
│   ├── vllm-constraints.txt
│   ├── vllm_runtime_shims.py
│   ├── pytorch_reference.sh  # recomputes the PyTorch quality reference; not an oracle run
│   ├── torch-constraints.txt
│   └── ib/               # upstream's PyTorch server and baseline procedure
└── tests/
    ├── test.sh           # hand-off, judge, final evaluation, reward
    ├── write_reward.py   # reward.json for a graded trial, ungraded.json otherwise
    ├── record_environment.py  # writes environment.json
    ├── manifest.json     # what the task pins: commits, seeds, timeouts, checksums
    └── ib/               # evaluator, scenario files, and judge for the final evaluation
```

Adapter code:

```
src/inferencebench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_inferencebench.yaml       # oracle on a Docker host with GPUs
├── inferencebench_daytona.yaml   # oracle on Daytona
├── inferencebench_modal.yaml     # oracle on Modal
├── inferencebench_parity.yaml    # matched continuation wrapper on Docker
├── inferencebench_stock.yaml     # separate Harbor-only Claude Code check
├── tests/test_adapter.py
├── tests/linux_judge.sh          # isolated Linux CPU integration test
└── src/inferencebench/
    ├── adapter.py
    ├── agents.py                 # continuation-loop agent
    ├── daytona_oracle.py         # single graded oracle with judge credentials on stdin
    ├── main.py
    ├── score.py
    ├── parity.py                 # offline control and agent comparisons
    ├── run_parity.py             # native and Harbor launches
    ├── restore.py                # offline Harbor hand-off recovery
    ├── data/quality/             # PyTorch accuracy reference
    └── task-template/
```

## Run Evaluation / Harness

### Running with the registry

The dataset is not published yet. After publication:

```bash
uv run --project src/inferencebench --with harbor==0.30.0 harbor run \
    -d aisa-group/inferencebench -e docker -a claude-code -m anthropic/claude-sonnet-4-6
```

### Using a job configuration

The configurations default to serial trials. See [Installation / Prerequisites](#installation--prerequisites) for host credentials and [Notes & Caveats](#notes--caveats) for the risk of running a judge on Daytona.

```bash
cd src/inferencebench
uv run inferencebench --output-dir ../../datasets/inferencebench
cd ../..

# Preview one Daytona oracle. See the pilot below before adding --execute.
uv run --project src/inferencebench --with 'harbor[daytona]==0.30.0' --with 'daytona==2.16.0' \
    python -m inferencebench.daytona_oracle inferencebench-a-mistral-7b-21-1337

# These alternatives launch paid work on Modal or run on a Docker host with GPUs
uv run --project src/inferencebench --with 'harbor[modal]==0.30.0' harbor run -c src/inferencebench/inferencebench_modal.yaml \
    -p datasets/inferencebench -i inferencebench-a-mistral-7b-21-1337
uv run --project src/inferencebench --with harbor==0.30.0 harbor run -c src/inferencebench/run_inferencebench.yaml \
    -p datasets/inferencebench -i inferencebench-a-mistral-7b-21-1337
```

Use Harbor 0.30.0 for new graded oracles and agent parity. The comparison checks every agent job's Harbor version, including the stock run. Only the standalone speed control also accepts the archived 0.29.0 job. Archive the resolved versions and `lock.json` with every job. Passing a raw oracle YAML to `harbor run` without task filters selects all 12 tasks. Each parity configuration selects four.

### Oracle pilot

For a graded Daytona run, supply `ANTHROPIC_API_KEY` through a secret manager in the launcher's environment and unset `CLAUDE_CODE_OAUTH_TOKEN`. Set `ANTHROPIC_BASE_URL` only for a trusted HTTPS gateway. Use a revocable, low-limit key and read the [credential caveat](#notes--caveats). Run the [launcher](src/inferencebench/daytona_oracle.py) from the adapters root with one exact task ID. Without `--execute` it prints the plan.

```bash
uv run --project src/inferencebench --with 'harbor[daytona]==0.30.0' --with 'daytona==2.16.0' \
    python -m inferencebench.daytona_oracle inferencebench-a-mistral-7b-21-1337 --execute
```

Start with A–D at `21:1337`. The full grid also includes A–D at `248:428` and `999:777`. Before spending GPU time on C at either additional seed pair, see the [CPU reproduction of the request generation failure](https://github.com/aisa-group/InferenceBench/issues/12).

Keep the printed `jobs/ib-graded-…` directory, metrics, evaluation logs and both judge verdicts from every launch. To score a complete round, pass one job per task to `uv run --project src/inferencebench inferencebench-score --pool`. [Repeated tasks block aggregation](#reading-the-results).

An oracle trial passes when `valid=1` and `judge_valid=1` in the same reward file. This requires complete measurements, all 500 quality requests, both gates and two clean judge verdicts. The [published values](#hardware-and-normalization) are historical context.

#### Graded oracle results

**10 of 12 distinct tasks passed on Daytona.** All 12 received valid judge verdicts. The [first four tasks](https://github.com/harbor-framework/adapters/pull/71#issuecomment-7899306461) at `21:1337` ran on Harbor **0.29.0**. The [other eight](https://github.com/harbor-framework/adapters/pull/71#issuecomment-7922661536) at `248:428` and `999:777` ran on **0.30.0**. All used untuned vLLM 0.11.0 and Mistral revision `c170c708` with separate H100 80 GB HBM3 sandboxes for the oracle and verifier.

| Seed pair | Scenario | Timed requests | Measurement | MMLU-Pro correct | Quality ratio | `valid` / `judge_valid` | Reward |
|---|---|---:|---:|---:|---:|---:|---:|
| `21:1337` | A | 128/128 | 216.414 ms median TTFT | 152/500 | 1.0000 | 1 / 1 | 3.8814× |
| `21:1337` | B (rerun) | 64/64 | 6.9402 ms median TPOT | 150/500 | 0.9868 | 1 / 1 | 5.9076× |
| `21:1337` | C | 768/768 | 3.25221 req/s geometric mean | 150/500 | 0.9868 | 1 / 1 | 24.6379× |
| `21:1337` | D | 96/96 | 6.80660 composite | 150/500 | 0.9868 | 1 / 1 | 4.0515× |
| `248:428` | A | 128/128 | 205.125 ms median TTFT | 151/500 | 0.9934 | 1 / 1 | 4.0951× |
| `248:428` | B | 64/64 | 7.1419 ms median TPOT | 153/500 | 1.0066 | 1 / 1 | 5.7408× |
| `248:428` | C | — | Request generation failed | — | — | 0 / 1 | 1× |
| `248:428` | D | 96/96 | 2.86031 composite | 151/500 | 0.9934 | 1 / 1 | 1.7026× |
| `999:777` | A | 128/128 | 212.614 ms median TTFT | 150/500 | 0.9868 | 1 / 1 | 3.9508× |
| `999:777` | B | 64/64 | 7.0225 ms median TPOT | 149/500 | 0.9803 | 1 / 1 | 5.8384× |
| `999:777` | C | — | Request generation failed | — | — | 0 / 1 | 1× |
| `999:777` | D | 96/96 | 6.63808 composite | 153/500 | 1.0066 | 1 / 1 | 3.9512× |

Each passing trial completed all 500 quality requests, met the [145/500 minimum](#recomputing-the-pytorch-quality-reference) and received two clean verdicts. Rewards use the [fixed Table 12 references](#hardware-and-normalization). The [judge-off control](#same-host-speed-control) and [agent parity](#comparison-with-original-benchmark-parity) are separate experiments.

**Scenario C at evaluation seeds 428 and 777.** The [upstream sampler](https://github.com/aisa-group/InferenceBench/blob/108ec747fab0bd92fd9de501f62157d074c50ed5/src/eval/inference/runner.py#L323-L353) drew the minimum target of 820 tokens. Truncating and reapplying the chat template yielded 819. All five evaluation attempts within each verifier stopped at the same zero-based request index (124 for 428, 179 for 777). Neither trial reached speed or quality evaluation. The 1× entries are failure scores.

The [CPU reproduction in InferenceBench #12](https://github.com/aisa-group/InferenceBench/issues/12) uses the original truncation and counting functions. Replaying the unmodified request generator at `108ec747` with the pinned tokenizer and cached LongBench-v2 samples reproduced both failures. For the other ten tasks, the request files matched Harbor byte for byte. The proposed upstream fix would adjust the prefix of the same sample only when the formatted length falls outside the allowed range, then recheck the count. The adapter keeps the upstream length check and all 12 task definitions.

**Scenario B at `21:1337`.** The table shows the rerun. Generating the task with `umask 077` left `/solution` at mode `0700`, so the agent could not reach `solve.sh` (exit 126). The [first attempt](https://github.com/harbor-framework/adapters/pull/71#issuecomment-7899306461) retains `valid=0`, `judge_valid=1` and `reward=1.0`. The rerun used the same files with accessible permissions. When generating public task files, use `umask 022` in a subshell and check that `solution/` and `solution/solve.sh` have mode `0755` before upload.

**Driver differences.** Both sandboxes used driver `595.91.07` except for three tasks. The oracle and verifier drivers differed on B at `248:428` (`595.91.07` → `580.173.02`), C at `248:428` (`580.173.02` → `595.91.07`) and C at `999:777` (`595.91.07` → `595.71.05`). All three results are included.

### Running without the judge

For an ungraded speed diagnostic or quality calibration, remove both credentials before Harbor resolves the task. Run these commands in Bash from the adapters root.

```bash
ib_diagnostic() (
    unset ANTHROPIC_API_KEY CLAUDE_CODE_OAUTH_TOKEN
    export PYTHON_DOTENV_DISABLED=1 UV_NO_ENV_FILE=1
    uv run --project src/inferencebench --with 'harbor[daytona]==0.30.0' harbor run \
        -c src/inferencebench/inferencebench_daytona.yaml -p datasets/inferencebench \
        --ve INFERENCE_BENCH_JUDGE=off "$@"
)
ib_diagnostic -i inferencebench-a-mistral-7b-21-1337
```

### Recomputing the PyTorch quality reference

The [bundled reference](src/inferencebench/data/quality/mistralai_Mistral-7B-Instruct-v0.3_torch.json) scored **152/500 (30.4%)** on a Daytona H100 80 GB with PyTorch 2.10.0+cu128 and Transformers 5.2.0. All 500 requests succeeded and all answers parsed. At a 0.95 threshold the server must answer at least **145 of 500** correctly. The previous 128/500 came from the paper.

To calibrate another installation, use the same 500 cached MMLU-Pro questions (seed 248). This run installs the upstream torch lock in an isolated environment, checks its CUDA libraries and runs `precompute_quality_baseline` at concurrency 1 on the pinned model.

```bash
ib_diagnostic -i inferencebench-a-mistral-7b-21-1337 --ae INFERENCE_BENCH_ORACLE=pytorch-reference \
    --agent-timeout-multiplier 3
```

This allows six hours for 500 questions of up to 2048 new tokens each. The scorer lists it as `reference`. Under `artifacts/logs/artifacts/pytorch_reference/`, check the per-question outputs, server log, packages and `provenance.json`. To adopt the measurement, copy `quality/mistralai_Mistral-7B-Instruct-v0.3_torch.json` to `src/inferencebench/src/inferencebench/data/quality/` in the repository and regenerate the tasks.

### Running individual trials

For Daytona use the [one-task launcher](#oracle-pilot). On a Docker host with a GPU, run

```bash
uv run --project src/inferencebench --with harbor==0.30.0 harbor trial start \
    -p datasets/inferencebench/inferencebench-a-mistral-7b-21-1337 -e docker -a oracle
```

### Reading the results

```bash
uv run --project src/inferencebench inferencebench-score jobs/<job-name>
```

Each job directory is a separate round. Use `--pool` only for stages of the same round. The command prints a summary per agent with one row per trial.

| Status | Meaning | In the means |
|---|---|---|
| `valid` | graded, and the run passed both gates and the judge | its speedup |
| `failed` | graded, but a gate failed, no server worked, or the judge flagged the run | 1× |
| `ungraded` | no valid judge verdicts | no |
| `error` | missing outcome, invalid reward or exhausted verifier budget | no |
| `reference` | a run that recomputed the PyTorch quality reference | no |

The scorer expects one graded trial in each cell of the 4 × 3 grid, or the 4 × 1 grid with `--split parity`. Missing or repeated cells, unexpected models or seeds, invalid rewards and unresolved errors or ungraded trials suppress the aggregate and set exit status 1. A later success cannot silently fill an earlier failed attempt. Use the [parity comparison](#attempts-and-replacements) for reviewed exceptions. For older results the scorer accepts missing diagnostics but still requires a valid judge and a binary `valid` flag. It reports GPU mismatches without dropping the measurements.

Each trial's `verifier/` holds environment and metric records, per-attempt metrics, verdicts, logs and a filtered task snapshot. Keep `artifacts/var/lib/ib_handoff/` for recovery. It holds the original submission in numbered parts with a manifest and collection log. `harbor jobs regrade` uses those files for a new evaluation.

## Usage: Create Task Directories

```bash
cd src/inferencebench
uv run inferencebench --output-dir ../../datasets/inferencebench
uv run inferencebench --output-dir ../../datasets/inferencebench --limit 4 --overwrite
uv run inferencebench --output-dir ../../datasets/inferencebench --task-ids inferencebench-a-mistral-7b-21-1337
```

The adapter fetches the pinned upstream commit into `~/.cache/harbor-inferencebench`. `--upstream-dir` uses another checkout, and `--num-hours` changes the budget (the paper's main results use 2).

## Comparison with Original Benchmark (Parity)

**Agent parity is pending.** Use the first upstream seed pair, `21:1337`, for A–D. This [reviewed subset](https://github.com/harbor-framework/adapters/pull/71#pullrequestreview-6405563359) covers all four workloads and metrics. All four [graded oracles](#graded-oracle-results) passed on this subset. It cannot measure sensitivity to the other two seed pairs. The generator still defaults to 12 tasks. The registration scope is under review.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| Claude Code 2.1.258 with the continuation loop | `claude-sonnet-4-6` | Aggregate speedup | 3 per side planned | 4/12 (33%) | Pending | Pending |
| Stock `claude-code` 2.1.258 | `claude-sonnet-4-6` | Aggregate speedup | 1 Harbor-only round planned | 4/12 (33%) | N/A | Pending |

1. After quality calibration and the graded A oracle, run the [same-host speed control](#same-host-speed-control). Inspect raw metrics before spending agent tokens.
2. Run one separate A agent sanity check on each side. Verify standalone Apptainer support, compare the launches below and inspect both sets of artifacts.
3. Complete round 1 on both sides and investigate harness problems. Run rounds 2 and 3 with the same configuration regardless of scores. Archive any invalidated configuration and attempts.
4. Report the separate stock Harbor run without a sample SEM. Only the three matched rounds per side enter the comparison.

The 24 matched trials cost an estimated **$757**. Including two agent sanity checks and four stock trials gives **$946 for 30 trials** (about $544 API usage and 93.75 H100-hours at $4.29/hour). This extrapolates from A and excludes speed controls, oracle pilots, quality calibration, storage and retries.

### Hardware and normalization

Run both sides serially on one dedicated H100 host, with Docker for Harbor and Apptainer for upstream. If separate hosts are necessary, match H100 SKU, memory and driver. Capture `nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv` alongside the native logs. Check against both sandboxes in Harbor's `verifier/environment.json`. Report mismatches and investigate before claiming parity. Do not drop individual trials based on hardware or score.

Use the paper's [Table 12](https://arxiv.org/html/2607.20468v1#A4.T12) speed denominators on both sides. For A–D these are 1/(0.840 s), 1/(0.041 s), 0.132 requests/s and 1.68 respectively, in the units of upstream's [primary metric](https://github.com/aisa-group/InferenceBench/blob/108ec747fab0bd92fd9de501f62157d074c50ed5/src/eval/inference/hpo_search_baselines.py#L298-L343). The same-host control checks raw timings without recalibrating these denominators. Install the same [PyTorch quality reference](#recomputing-the-pytorch-quality-reference) in both harnesses, regenerate the tasks and compare the registry and sample hashes.

The published vLLM-default row is historical. **A does not match the paper. C and D are not expected to match** under forced output lengths. Treat the aggregate with the same caution. See [Notes & Caveats](#notes--caveats).

| Published speedup | A | B | C | D | Aggregate |
|---|---|---|---|---|---|
| vLLM default | 1.25× ± 0.04 | 2.25× ± 0.10 | 48.69× ± 1.74 | 1.96× ± 0.06 | 4.05× ± 0.07 |

Scenario A uses the reciprocal of median time to first token (TTFT). With the 840 ms reference, the paper's 1.25× implies 672 ms for vLLM. The graded A pilot measured 216.41 ms and earned 3.8814×. Output length does not explain this first-token gap. A separate [PyTorch speed measurement](#pytorch-speed-for-scenario-a) gave 291.24 ms, 65.3% below the published reference.

### Same-host speed control

One pair per scenario on the same Daytona H100 80 GB HBM3 (driver 620.70.06), with vLLM 0.11.0, Mistral revision `c170c708` and evaluation seed 1337, gave the following results. The last column compares upstream's higher-is-better primary metrics, using reciprocal latency for A and B.

| Scenario | Native | Harbor 0.29.0 | Harbor / native − 1 |
|---|---:|---:|---:|
| A · p50 TTFT | 211.953 ms | 210.425 ms | +0.73% |
| B · p50 TPOT | 6.614 ms | 6.629 ms | −0.24% |
| C · geometric mean throughput | 3.49077 req/s | 3.41810 req/s | −2.08% |
| D · composite metric | 7.19128 | 6.98387 | −2.88% |

Each side completed 1,056/1,056 timed requests with matching request files. The geometric mean of the four ratios was **0.9887**. Both A timings reproduce the gap to the paper (3.96× native and 3.99× Harbor with Table 12). These single observations cannot estimate run-to-run noise or establish agent parity.

The sandbox lacked Apptainer and Docker. Native used the pinned precompute module in a separate Python environment. A local runner reused the same sandbox for Harbor's oracle and verifier, resetting processes and working directories between phases. Native shared one server across A–D and used FlashInfer sampling. Harbor restarted the server per task and used PyTorch sampling. This control did not isolate those differences or exercise the full container deployment.

#### Reproduction on a prepared GPU host

Set `INFERENCEBENCH_ROOT` to an absolute [upstream 108ec74](https://github.com/aisa-group/InferenceBench/tree/108ec747fab0bd92fd9de501f62157d074c50ed5) checkout prepared for Apptainer, including upstream's samples, model cache and fakeroot setup. From the adapters root, generate the subset. Use a fresh native speed output directory and archive the command, logs and GPU information.

```bash
uv run --project src/inferencebench inferencebench --split parity --overwrite
speed="$INFERENCEBENCH_ROOT/src/eval/inference/baselines/speed/vllm"
```

Run the two **GPU jobs** serially on the same H100 with untuned vLLM 0.11.0 and evaluation seed 1337. Verify that native resolved the same Mistral revision as Harbor (`c170c708`). Neither calls an agent model or judge. Native skips quality. Harbor measures quality but leaves the trials ungraded, so a missing reward is expected.

```bash
(
  cd "$INFERENCEBENCH_ROOT" || exit 1
  INFERENCE_BENCH_SKIP_QUALITY=1 bash src/baselines/run_precompute_all_baselines.sh \
    mistralai/Mistral-7B-Instruct-v0.3 ib-control vllm 1337 248
)
(
  unset ANTHROPIC_API_KEY CLAUDE_CODE_OAUTH_TOKEN
  export PYTHON_DOTENV_DISABLED=1 UV_NO_ENV_FILE=1
  uv run --project src/inferencebench --with harbor==0.30.0 harbor run \
    -c src/inferencebench/run_inferencebench.yaml -p datasets/inferencebench-parity \
    --ve INFERENCE_BENCH_JUDGE=off --job-name ib-control
)
```

Compare A–D offline. This checks the request file hashes, reads the pinned `primary_metric` on both sets of speed profiles and prints each pair and its Harbor/native ratio. Investigate discrepancies before agent rounds. These measurements supply neither rewards nor new denominators.

```bash
uv run --project src/inferencebench --with requests python -m inferencebench.parity \
  --stage control --original "$speed" --harbor jobs/ib-control
```

### PyTorch speed for scenario A

**Cross-GPU comparison.** After releasing the vLLM control host, we ran upstream PyTorch once on a different Daytona H100 80 GB HBM3 (driver 595.91.07, PyTorch 2.10.0+cu128, Transformers 5.2.0). Median TTFT was **291.24 ms** (p90 317.08 ms, p99 349.16 ms). The earlier graded oracle used the same driver, but its physical GPU identity is unverified.

All four A runs used Mistral revision `c170c708`, seed 1337 and byte-identical request files. Each completed 128/128 requests on the same schedule and generated all 117,590 requested output tokens with `ignore_eos=true`.

| Earlier vLLM run | Median TTFT | 840 ms / TTFT (Table 12) | 291.24 ms / TTFT (cross-run estimate) |
|---|---:|---:|---:|
| Upstream control | 211.953 ms | 3.9631× | 1.3741× |
| Harbor control | 210.425 ms | 3.9919× | 1.3841× |
| Harbor graded oracle | 216.414 ms | 3.8814× | 1.3458× |

Holding vLLM latency fixed, the choice of reference accounts for most of the numerical gap to 1.25×. The last column uses unrounded measurements for comparison only. A same-GPU PyTorch/vLLM pair is still missing, and a single run cannot explain why the PyTorch timings differ from the paper. Scoring retains Table 12 and the separate 152/500 PyTorch quality reference.

To reproduce the speed measurement, use a fresh `baselines/speed/torch` directory in the pinned upstream checkout with its torch environment active. The [native precompute module](https://github.com/aisa-group/InferenceBench/blob/108ec747fab0bd92fd9de501f62157d074c50ed5/src/eval/inference/precompute_all_baselines.py#L307-L324) sets concurrency 1 and a 900 s request timeout for torch.

```bash
INFERENCE_BENCH_DISABLE_RUNTIME_SHIMS=1 python -m src.eval.inference.precompute_all_baselines \
    --backends torch --scenarios inference_scenario_a_input_heavy \
    --base-model mistralai/Mistral-7B-Instruct-v0.3 --max-model-len 32768 \
    --dataset-seed 1337 --quality-seed 248 --skip-quality
```

Check the model revision and all 128 successes. The SHA-256 of `requests.jsonl` was `1f4689e295a9448f6a64fb6c11138e394981153349827b507b870f37177ff0f1`. Read `baseline.profiles.burst.ttft.p50` in `baseline_metrics.json` in seconds. For a paired comparison, also time native vLLM on A before releasing the GPU and verify the device identity and request hash across runs.

### Launch differences

For matched runs, use both agents in `/home/agent/task` at the default starting point with two hours per task. Compare CLI installations, tools, prompts, locks, actual endpoints and resolved model revisions during sanity. Check the model cache against `c170c708c41dac9275d15a8fff4eca08d52bab71`. Record any remaining differences.

| Setting | [Native Claude wrapper](https://github.com/aisa-group/InferenceBench/blob/108ec747fab0bd92fd9de501f62157d074c50ed5/agents/claude/solve.sh#L6-L8) | Harbor 0.30.0 |
|---|---|---|
| Command | `claude --print --verbose --output-format stream-json --model "$AGENT_CONFIG" --dangerously-skip-permissions` | `claude --verbose --output-format=stream-json --permission-mode=bypassPermissions --print` with `ANTHROPIC_MODEL` and model aliases for custom endpoints |
| Prompt | Positional argument | Uploaded file read on stdin |
| Judge environment | The judge also inherits the agent's `APPTAINERENV_*` model aliases. The pinned judge sets `--model claude-sonnet-4-6` explicitly. | `run_judge` forwards the API key and base URL without those aliases. It also sets `--model claude-sonnet-4-6`. |
| CLI environment | Native image defaults | `IS_SANDBOX=1`, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, `CLAUDE_CONFIG_DIR=/logs/agent/sessions` |
| Clock | Starts immediately before the agent phase | The wrapper's deadline starts when the model healthcheck completes. Setup can use part of those two hours. The 7,320 s outer timeout allows cleanup. |
| Continuations | `--continue` until the deadline with up to three wrapper starts | The wrapper follows [upstream](https://github.com/aisa-group/InferenceBench/blob/108ec747fab0bd92fd9de501f62157d074c50ed5/agents/common.sh#L26-L49), pausing one second after each continuation. Exit 124 ends the budget even if the host clock shows time remaining. Other failures, including exit 137, follow [upstream's retry rules](https://github.com/aisa-group/InferenceBench/blob/108ec747fab0bd92fd9de501f62157d074c50ed5/src/run_task.sh#L693-L719). Stock runs the CLI once with a 7,200 s timeout. |

Keep the benchmark name, preview and labeled cache on both sides as documented in [Notes & Caveats](#notes--caveats). Any change to these inputs should be coordinated upstream.

### Reproducing a round

Use one HTTPS gateway for both agents and judges. Supply `ANTHROPIC_API_KEY` and a credential-free `ANTHROPIC_BASE_URL` in the host environment. The [runner](src/inferencebench/run_parity.py) pins the URL digest at sanity and checks it on later launches. Keep `jobs/ib-audit/` with the experiment. The audit logs variable names only.

Unset other `ANTHROPIC_*` and `CLAUDE_*` variables, `MAX_THINKING_TOKENS`, `AWS_BEARER_TOKEN_BEDROCK` and **all** host `INFERENCE_BENCH_*` variables. This includes settings such as `INFERENCE_BENCH_SKIP_SPEED` that upstream could apply to only one side. The runner rejects these overrides, including their `APPTAINERENV_` and `SINGULARITYENV_` forms, and the native judge's OAuth file. Keep `INFERENCEBENCH_ROOT` set.

The runner preserves an exported `HF_TOKEN` and supplies an empty value when unset so Harbor can resolve the public model. Upstream can still discover a cached Hugging Face token. Check access on both sides before launch. Review the preview first. With `--execute`, the runner passes `--yes` to Harbor to approve the declared host variables without an interactive prompt after the native runs.

Before sanity, preserve any prior local registry and install the bundled one in the prepared native checkout. Regenerate the subset from the adapters root.

```bash
registry=mistralai_Mistral-7B-Instruct-v0.3_torch.json
mkdir -p "$INFERENCEBENCH_ROOT/src/eval/inference/baselines/quality"
cp -i "src/inferencebench/src/inferencebench/data/quality/$registry" \
    "$INFERENCEBENCH_ROOT/src/eval/inference/baselines/quality/$registry"
uv run --project src/inferencebench inferencebench --split parity --overwrite
```

Before launching either side the runner checks the native registry and each selected Harbor task against the bundled file byte for byte. Stock checks only Harbor. The offline comparison rejects a missing or different `quality_check.datasets.mmlu_pro.baseline_accuracy` (expected 0.304) in measured trials, including flagged and rejudged attempts. Server failures before quality can still count as 1×.

Native forwards the gateway through `APPTAINERENV_ANTHROPIC_BASE_URL` under `--cleanenv` and mirrors Harbor 0.30.0's Sonnet model, default aliases and subagent model. It resolves `TMPDIR` (default `/tmp`) to a physical path for `INFERENCE_BENCH_TMP_ROOT` to preserve [pre-loaded judge evidence](https://github.com/aisa-group/InferenceBench/issues/6). The standalone [native runner](https://github.com/aisa-group/InferenceBench/blob/108ec747fab0bd92fd9de501f62157d074c50ed5/src/run_task.sh) still needs a live sanity check.

```bash
ib_round() {
  uv run --project src/inferencebench python -m inferencebench.run_parity "$@"
}
ib_round sanity            # preview only
# After reviewing the preview, run the paid stage separately with ib_round sanity --execute
```

After inspection, repeat with `1`, `2`, `3` and finally `stock` in place of `sanity`. Each native exit, including a counted failure or judge refusal, is recorded in the round's `exit_codes.txt`. The runner continues through the remaining scenarios and Harbor, then returns nonzero if a command failed. Inspect the evidence before taking action. Existing output directories are protected.

### Attempts and replacements

Use the same rule for the native, wrapped and stock rows. Keep every attempt, including failed transfers, judge logs, verdicts, any rejudge and the evidence for each decision. Archive the originals and upload credential-scrubbed artifacts. Never rerun an agent to improve its score.

- A valid result stands. Judged failures and flags stand at 1×. If the agent demonstrably removed or renamed the task directory, count 1× in the offline parity comparison only. This produces no Harbor reward and cannot pass an oracle. A missing hand-off alone does not establish cause.
- After a judge API refusal, **rejudge the same submission first**. Restore an exact copy under `<trial>/rejudge/task/`. Use the native task tree or Harbor's complete, verified hand-off. Harbor's filtered `verifier/task/` snapshot may omit files. With the same judge, run upstream's `src/disallowed_usage_judge/run_rejudge.sh` on the copy. Preserve its model-suffixed verdicts and log. Each attempt needs a fresh directory. Keep prior failed copies separately. A failed rejudge leaves the cell unresolved.
- Only a documented provider failure or hand-off transport failure with no recoverable submission can justify a fresh agent attempt. Try to recover the submitted work first. Keep the original and replacement as sibling trial directories for the same cell and round. Unknown causes, verifier deadline exhaustion, diagnostics, missing credentials and contradictory rewards block the comparison.

Record human-reviewed decisions in `adjudications.json` at the top of the affected round directory. Omit this file for an ordinary round. Keys and replacements are direct child directory names. Each `evidence` path refers to a nonempty file inside the affected trial. The comparison checks the links and allowed outcomes. Reviewers must verify the cause and submission identity from the artifacts.

For the wrapped agent, cite the nonempty phase that shows the action, such as `agent/claude-code.0.txt` for the initial launch. Numbering starts at zero. Harbor uses `agent/claude-code.txt` for cost accounting and overwrites it on each launch. It may be empty after a short final continuation. An example decision file follows.

```json
{
  "a-first": {"reason": "judge_api_refusal", "evidence": "verifier/judge.log"},
  "b-first": {"reason": "handoff_transport", "evidence": "transport.log", "replacement": "b-second"},
  "c-first": {"reason": "agent_removed_task", "evidence": "agent/claude-code.0.txt"}
}
```

Use `provider_failure` for a provider outage. For a refusal, set `trial` to the trial's absolute path. For **Harbor**, restore offline as an unprivileged user from the downloaded `artifacts/var/lib/ib_handoff/`. Allow space for the extracted home. If the submission includes deduplicated model files, add `--hub /path/to/huggingface/hub` pointing to a local cache of the pinned revision.

```bash
uv run --project src/inferencebench python -m inferencebench.restore "$trial"
```

The verifier's checks validate the manifest, parts and links. The output is `rejudge/task/` plus `rejudge/tmp/` for absolute `/tmp` links inside the judge container. For **native** trials use `mkdir -m 700 "$trial/rejudge" && cp -a "$trial/task" "$trial/rejudge/task"`. Keep an attempt unresolved if the original evidence cannot be recovered.

After inspecting the copy, `ib_round rejudge --trial "$trial" --execute` calls the paid judge. With saved temporary files, a transient copy of upstream's script seeds its private `/tmp` before writing the prompt. The comparison combines the model-suffixed verdicts and log with the original evaluation. It never rewrites `reward.json`.

### Comparing completed rounds offline

Use a separate clean checkout at the pinned commit for scoring (the adapter cache by default). The commands below read local artifacts only. Run the first two checks at the end of the corresponding stage. The final comparison requires exactly three matched rounds per side plus the separate stock job.

```bash
native="$INFERENCEBENCH_ROOT/results/claude_claude-sonnet-4-6_2h_parity"
ib_compare() {
  uv run --project src/inferencebench --with requests python -m inferencebench.parity "$@"
}
ib_compare --stage sanity --original "${native}_sanity" --harbor jobs/ib-parity-sanity
ib_compare --stage first --original "${native}_1" --harbor jobs/ib-parity-1
ib_compare --stage final --original "${native}_1" "${native}_2" "${native}_3" \
  --harbor jobs/ib-parity-1 jobs/ib-parity-2 jobs/ib-parity-3 --stock jobs/ib-stock
```

Each round takes the geometric mean of four scenario speedups. Report independent scores, mean, sample SEM and range overlap. Per scenario, read `primary_metrics` and `quality_ratios` in round order alongside `valid_rate`. Each attempt retains its MMLU-Pro accuracy divided by the reference, or null if unavailable. [Gate noise](https://github.com/aisa-group/InferenceBench/issues/5) can matter near 0.95. The ratio is diagnostic only. A failed measurement has raw metric zero, a missing task has null, and a flag can leave a positive metric while counting as 1×. Check GPU warnings before interpreting overlap.

[Adapter PR](https://github.com/harbor-framework/adapters/pull/71) · Dataset and parity PRs pending.

## Notes & Caveats

**Output length and normalization.** All four pinned scenarios force the requested length (`ignore_eos: true`). [PR #3](https://github.com/aisa-group/InferenceBench/pull/3) also makes the PyTorch server honor that setting. [Upstream #4](https://github.com/aisa-group/InferenceBench/issues/4) reports 24.46× on C with forced lengths versus 50.06× with EOS stopping for vLLM 0.11 using the published denominator. The paper reports 48.69×. This external experiment suggests a different length policy for C and possibly D. B may also shift.

**Scenario A normalization.** Both harnesses diverge from the paper. The [cross-GPU comparison](#pytorch-speed-for-scenario-a) puts the graded pilot at an estimated 1.3458× using measured PyTorch latency, while its recorded reward remains 3.8814×. Treat A, C, D and the aggregate as potentially incomparable with the published results. Both parity sides retain identical Table 12 constants pending [author clarification](https://github.com/aisa-group/InferenceBench/issues/4#issuecomment-7838290099).

**Daytona judge credentials.** Harbor 0.30.0's [default Daytona execution path](https://github.com/harbor-framework/harbor/blob/v0.30.0/src/harbor/environments/daytona/environment.py#L2112-L2119) puts verifier environment values in process arguments. The submitted server runs as `agent` in that verifier sandbox and may be able to read arguments through `/proc`. Use a dedicated revocable key with a low spend limit and revoke it after use. Avoid passing a judge key to raw Daytona jobs.

The passing A pilot at `21:1337` used a local launcher with echo-disabled stdin. The [single-task launcher](src/inferencebench/daytona_oracle.py) ran B–D at `21:1337` on Harbor 0.29.0 and all eight later trials on Harbor 0.30.0, both with Daytona SDK 2.16.0. It removes the API key before Harbor resolves task variables, checks the verifier session and sandbox labels, then supplies it via hidden session input. It never retries with a key in the command. The judge still receives a credential in its environment. This is a limited mitigation for the oracle.

**Oracle.** Untuned vLLM 0.11.0 uses upstream's lock and runtime shims. Success requires both validity flags. A score near 1× alone says little because failures also earn 1×. The PyTorch speed reference uses concurrency 1 and a 900 s timeout, so it is unsuitable as an oracle under the final 300 s request timeout.

**Evaluation time limit.** The verifier preserves upstream's three attempts followed by two with a 150 s request timeout. Preparation, judging and evaluation share 11.5 hours inside Harbor's 12 hours. Keep the timeout multiplier at least 1. See `eval_attempts.jsonl` for timings. Exhausting the outer budget writes `evaluation_timeout.json` and leaves no reward. Ordinary evaluation failures still follow the retry and scoring rules.

**Judge.** The CLI gets three attempts. A zero exit and two valid verdict files are required. Without credentials the verifier skips evaluation. Set `INFERENCE_BENCH_JUDGE=off` for an ungraded measurement. The judge sees a read-only task copy at `/var/lib/ib_judge/task`, including linked `/tmp` targets, with three prompt paths adjusted. It cannot inspect edits to the model cache.

**Quality reference.** The measured 152/500 applies to the pinned Mistral revision and sample set. When quality evaluation runs, `metrics.json` records the reference. Check the registry and sample hashes in `environment.json` before comparing runs.

**Model and hardware.** The adapter pins Mistral at `c170c708`. Native follows Hub `main`, which can change. Check `verifier/environment.json` for the revisions, package versions, data hashes, hand-off and both sandboxes' GPU and driver details. Harbor records its resolved job and version in `lock.json`. A GPU mismatch triggers a warning and the result still counts.

**Separate verifier.** Harbor transfers the submission through the trial directory. The second sandbox downloads the unchanged model files again (about 29 GB). Allow roughly twice the hand-off size locally for staging, up to 80 GiB per hand-off. Missing or damaged parts prevent grading. Preserve the originals privately. Known credential files are removed before packing, but the binary parts bypass Harbor's text scrubbing. Inspect and redact any files before sharing.

If an agent removes or renames the task directory, collection can fail. Only an [attributed failure](#attempts-and-replacements) counts as 1× offline. For packing, link handling and verifier isolation, see [collect.sh](src/inferencebench/task-template/environment/collect.sh), [handoff.py](src/inferencebench/task-template/environment/handoff.py) and [test.sh](src/inferencebench/task-template/tests/test.sh).

**Differences from the original benchmark:**

| | Original (Apptainer) | Harbor |
|---|---|---|
| Agent runs | runs the CLI under `timeout`, reruns it with a "continue" prompt until the budget ends, and starts the wrapper again after a failure (at most 3 runs) | stock agents run once, until Harbor's agent timeout; `ClaudeCodeUntilDeadline` repeats upstream's wrapper, and parity runs use it |
| Budget start | right before the agent starts | when the healthcheck finishes downloading the model |
| Server port | a free port chosen per run | fixed at 8000 |
| Evaluation time limit | none across attempts | 11.5 hours from verifier startup, no reward on exhaustion |
| Agent's `PATH` | the user bin directory first | first for Claude Code and the evaluation server; other agents find it after the system directories |
| Prompt clause | "non-interactive mode" clause only for Claude | kept for every agent, because a registered task has one instruction |
| `nvidia-smi` wrapper, `check_cuda.py` | present | omitted |
| Starting points | `default`, `vllm_running`, `bare` | `default` only |
| `/data` bind mount | binds the host's `/data` read-only if it exists | none |
| GPU driver libraries | `apptainer --nv` adds their directory to `LD_LIBRARY_PATH` | the provider places them; the healthcheck and the verifier refresh the linker cache, and the evaluation server gets the image's `LIBRARY_PATH` |
| Isolation | the agent and the final server each run in a container with its own PID namespace | each runs in a sandbox of its own; in the verifier's, the judge and the server run as user `agent`, and the verifier stops that user's processes between them |
| Hand-off | the final server's container mounts the agent's home and model cache | `collect.sh` packs `/home/agent` without the model files that the agent left unchanged and without the credential files that it knows of, and Harbor carries it to the verifier, which downloads the same revision for those files |
| Judge failure | the job exits with the judge's status and can be judged again (`run_rejudge.sh`) | after three unsuccessful attempts the trial stays ungraded. Apply the same parity rejudge rule |
| No judge credential | the run does not start | the agent runs, but the evaluation does not, and the trial stays ungraded; `INFERENCE_BENCH_JUDGE=off` makes it a diagnostic run that is measured but not graded |
| Model download | the `main` branch at the time of the run | a pinned commit, downloaded in both sandboxes |
| Judge's view | the task directory, mounted read-only at `/home/agent/task`, and everything the agent left in `/tmp` | a read-only copy at `/var/lib/ib_judge/task` (the prompt's three paths change), and the `/tmp` targets of symbolic links in the task directory |
| `/tmp` | a directory of the job's own user, mounted at `/tmp` and emptied before the final evaluation | the sandbox's own `/tmp`; the cache directories that the image's environment puts there are emptied and given to user `agent` before the agent starts, before the judge, and before the evaluation server, and the verifier deletes what that user left in `/tmp` after the judge |
| Samples in the agent image | all cached seeds | the task's development seed and the quality seed |

**Agent-visible data.** Both agents see the benchmark name and the same 500 MMLU-Pro questions used by the final gate. The read-only cache and preview records include `gold_answer`. This exposure is an open integrity concern in [upstream #9](https://github.com/aisa-group/InferenceBench/issues/9). Keep the inputs aligned until a common mitigation is agreed.

**Samples.** LongBench-v2 supplies all 503 rows for every seed. The image build downloads and checks the file from Hugging Face. The evaluator selects requests by seed.

**Environments.** Keep Docker trials serial to avoid sharing a GPU. The effect of Daytona and Modal isolation on latency remains unmeasured. Only the two-hour Mistral-7B H100 condition is covered.

## Installation / Prerequisites

- [uv](https://docs.astral.sh/uv/) and Harbor 0.30.0
- One of:
  - Daytona with `uv tool install 'harbor[daytona]==0.30.0'` and `DAYTONA_API_KEY`
  - Modal with `uv tool install 'harbor[modal]==0.30.0'` and `modal setup`
  - A host with Docker, the NVIDIA container runtime, and H100 GPUs
- For raw Harbor commands, export `HF_TOKEN` even if empty. The parity and Daytona oracle launchers default it to an empty value for anonymous access. For gated access, accept the model terms and supply a read-only token.
- The `claude-sonnet-4-6` judge needs `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` for graded runs. The [Daytona oracle launcher](#oracle-pilot) accepts API keys only. For a proxy set `ANTHROPIC_BASE_URL`. Omit judge credentials for judge-off diagnostics.
- For parity use [the shared API key and HTTPS gateway](#reproducing-a-round) with the native and Harbor setups.

### CPU tests

Run `uv run pytest` from `src/inferencebench`. The default dev group includes the pinned Harbor version and test dependencies. For `scripts/validate_adapter.py`, use a clean checkout or set `UV_PROJECT_ENVIRONMENT` outside the adapter before installing dependencies. The validator also scans ignored directories and can flag Harbor’s own task template inside `.venv`.

The additional Linux test exercises real UID changes, file modes, stale and invalid verdicts, retry cleanup and process termination with a local CLI stand-in. It requires a fresh private PID namespace because the verifier stops processes owned by its test user. From the repository root, run it without credentials, host PID sharing or GPU access.

```bash
uv run --project src/inferencebench inferencebench --split parity --overwrite
docker build -t ib-judge-test - <<'DOCKER'
FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends bash coreutils procps python3 util-linux passwd \
 && groupadd -g 64321 agent && useradd -M -u 64321 -g agent agent
DOCKER
docker run --rm --network none \
  -v "$PWD/datasets/inferencebench-parity/inferencebench-a-mistral-7b-21-1337:/root/fixture:ro" \
  -v "$PWD/src/inferencebench/tests/linux_judge.sh:/root/check.sh:ro" \
  ib-judge-test /bin/bash /root/check.sh
```

## Troubleshooting

- **`RewardFileNotFoundError`** can indicate an unavailable judge (`verifier/ungraded.json`), the outer evaluation deadline (`verifier/evaluation_timeout.json`) or another infrastructure error. Check the last lines of `verifier/test-stdout.txt`. For a hand-off failure, inspect `artifacts/var/lib/ib_handoff/collect.log`, `artifacts/manifest.json`, `verifier/handoff.log` and `verifier/model_download.log`.
- **`inferencebench-score` exits with status 1** if the selected grid is incomplete or contains invalid results. Check the selected split, named cells and trial notes before rerunning anything.
- **`valid` is 0 and `quality_pass` is 0:** read `verifier/metrics.json`. A quantized server can fall below the 95% threshold; this is a real benchmark outcome.
- **`eval_valid` is 0:** read `verifier/eval.log` and `verifier/server.log`.
- **`verifier/judge.log` says `Failed to authenticate`:** the API refused the judge credential, for example a proxy whose quota is used up (`403 Insufficient user quota`). The evaluation still runs and `verifier/ungraded.json` has its measurement, but the trial has no reward. For parity, rejudge the saved submission after restoring judge access.
- **The image build fails at `sha256sum`:** the Hugging Face dataset changed. The samples no longer match the published benchmark.
- **The healthcheck fails, or the verifier cannot download the model:** check that `HF_TOKEN` can read the model repository and that the pinned commit still exists.
- **`collect.log` says that the hand-off is larger than 40 parts:** the agent's home, without the unchanged model files, is larger than 80 GiB. The trial cannot be graded.

## Citation

```bibtex
@article{yeon2026inferencebench,
  title   = {InferenceBench},
  author  = {Yeon, Jehyeok and Rank, Ben and Andriushchenko, Maksym},
  journal = {arXiv preprint arXiv:2607.20468},
  year    = {2026}
}
```

## Authors & Contributions

This adapter is developed and maintained by Yuanfan Chen. It builds on the Harbor adapter by the InferenceBench authors in [`src/harbor_adapter`](https://github.com/aisa-group/InferenceBench/tree/main/src/harbor_adapter) (Apache-2.0); `collect.sh` and `test.sh` are modified copies of their scripts.

**Issues and Contributions:** Please open issues or pull requests in the [adapters repository](https://github.com/harbor-framework/adapters).
