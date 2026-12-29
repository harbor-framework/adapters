# TLAPS-Bench → Harbor Adapter

## Overview

This adapter converts the [TLAPS-Bench proof-from-scratch suite](https://github.com/specular-org/TLAPS-Bench/tree/39b334f93981b359da8388a7422cc736f26368f6) to Harbor tasks. The default selection matches the original CLI's `current` set. Each task gives **one agent session** all the targets in a TLA+ module. The primary score is the fraction of trusted proof units across scored modules.

| Selection | Modules | Proof units | Modules with references |
| --- | ---: | ---: | ---: |
| `current` (default) | 9 | 57 | 1 |
| `retired` | 114 | 245 | 74 |
| `next` | 2 | 13 | 0 |
| `all` | 125 | 315 | 75 |
| `verified` (oracle subset) | 75 | 138 | 75 |
| `parity` (proposed sample) | 6 | 38 | 1 |

All 125 modules can be evaluated by an agent. The last two rows select subsets of the corpus. Use `current` to match upstream’s default evaluation and `verified` to run the oracle.

Harbor 0.32.0 on Linux arm64 [passed all 75 reference modules](https://github.com/harbor-framework/adapters/pull/210) with 138 of 138 trusted proof units, zero retries and zero exclusions. FLASH accounts for 15 targets and the 74 retired modules account for 123. Model parity and dataset publication are pending.

## What is TLAPS-Bench?

[TLAPS-Bench](https://github.com/specular-org/TLAPS-Bench/blob/39b334f93981b359da8388a7422cc736f26368f6/README.md) asks agents to prove properties of protocols and systems using the TLA+ Proof System (TLAPS). For example, the FLASH module contains 15 proof targets. The agent can reuse proved lemmas across those targets. A target earns credit only when the checker trusts its proof and all its local theorem dependencies.

The adapter follows the upstream [module manifest](https://github.com/specular-org/TLAPS-Bench/blob/39b334f93981b359da8388a7422cc736f26368f6/benchmark/proof-from-scratch-module/manifest.json) and [problem sets](https://github.com/specular-org/TLAPS-Bench/blob/39b334f93981b359da8388a7422cc736f26368f6/benchmark/problem-sets.json). It implements the interactive agent workflow. The historical proof-completion mode and tool-free, single-turn backends use different prompts and are outside its scope.

## Adapter Features

- Calls the pinned upstream manifest loader, prompt builder and verification policy. The module, context files, proof-unit IDs, order and instructions come directly from upstream.
- Gives the agent a writable target in `/workspace`, read-only dependencies, proof libraries, SANY, TLAPM, Apalache, upstream skills and `check_proof_bin`. The supplied [Codex configuration](codex.toml) exposes upstream's blocking `check_proof` and `run_tlapm` MCP tools. No custom Harbor agent is needed.
- Transfers only the target file to a separate verifier. The verifier runs a fresh canonical check with the original checker and parses dependency-closed trust using the original result parser. The agent cannot submit scratch dependencies or cached self-checks.
- Records per-module reward `k / n`, counts and completion in `reward.json`, plus the numeric reward in `reward.txt`. The [job metric](src/tlaps_bench/metric.py) computes `sum(k) / sum(n)` and a separate all-targets module pass rate. For a 1/1 and a 1/2, the primary score is 2/3.

## Generated Task Structure

```text
datasets/tlaps-bench-verified/tlaps-bench-cantor-cantor1/
├── task.toml                         # specular-org/tlaps-bench-cantor-cantor1
├── instruction.md                    # upstream prompt
├── environment/
│   ├── Dockerfile
│   ├── install-tools.sh
│   ├── task/                         # canonical module and declared context
│   └── LICENSE, LICENSES/, NOTICE
├── tests/
│   ├── Dockerfile, install-tools.sh, task/
│   ├── test.sh
│   └── verify.py
└── solution/                         # only when a reference is available
    ├── solve.sh
    └── solution.tla
```

The separate test build context supports Harbor 0.23 as well as 0.32. Grading writes `check.result` and, when the checker produces a module record, `module_result.json` under the trial's `verifier/` directory. The submitted module is retained under `artifacts/workspace/`.

## Run Evaluation / Harness

### Registry

The proposed dataset ID is `specular-org/tlaps-bench`. The following commands require publication of the indicated tags. For now use the local commands below.

```bash
harbor run -d specular-org/tlaps-bench@verified -a oracle -n 1
harbor run -d specular-org/tlaps-bench@v1.0 -a codex -m "openai/$MODEL" -n 1 \
  --agent-kwarg version=0.180.0 --agent-kwarg config=src/tlaps-bench/codex.toml \
  --agent-kwarg reasoning_effort=high
```

### Local runs

From the **adapters repository root**, use [the reference configuration](run_tlaps-bench.yaml) to enable the proof-unit metric. These commands require Docker and make no model calls.

```bash
# Quick check on one small module
uv run --project src/tlaps-bench --frozen tlaps-bench --task-ids Cantor/Cantor1.tla --require-oracles
harbor trial start -p datasets/tlaps-bench-selected/tlaps-bench-cantor-cantor1 -a oracle

# Full oracle subset
uv run --project src/tlaps-bench --frozen tlaps-bench --split verified --require-oracles
harbor run -c src/tlaps-bench/run_tlaps-bench.yaml --job-name tlaps-oracle

# Negative control on the current benchmark
uv run --project src/tlaps-bench --frozen tlaps-bench
harbor run -c src/tlaps-bench/run_tlaps-bench.yaml -p datasets/tlaps-bench -a nop --job-name tlaps-empty

# Recompute the metric from a finished single-agent, single-attempt job
uv run --project src/tlaps-bench --frozen python -m tlaps_bench.metric --job-dir jobs/tlaps-oracle
```

Use a fresh job name for every repetition. For a model evaluation, set the provider key and exact model ID in the caller's environment. The Codex example in the parity section also works on `-p datasets/tlaps-bench`.

## Usage: Create Task Directories

Run these commands inside `src/tlaps-bench/`. The generator downloads a SHA-256-checked archive of [39b334f9](https://github.com/specular-org/TLAPS-Bench/commit/39b334f93981b359da8388a7422cc736f26368f6) or exports that commit from a local Git checkout.

```bash
uv sync --frozen
uv run --frozen tlaps-bench --help
uv run --frozen tlaps-bench --split all --list
uv run --frozen tlaps-bench --split all
uv run --frozen tlaps-bench --split verified --require-oracles
uv run --frozen tlaps-bench --split parity --no-oracles
uv run --frozen tlaps-bench --task-ids Cantor/Cantor1.tla tlaps-bench-ivy-examples-ticket
uv run --frozen tlaps-bench --split retired --limit 3 --output-dir ../../datasets/tlaps-small
```

- Output defaults to `datasets/tlaps-bench` at the repository root, with `-<split>` for other splits or `-selected` for explicit IDs. An installed wheel uses the working directory as its root. Existing tasks are skipped. `--overwrite` replaces selected matching tasks only. Use distinct output directories to keep cohorts separate.
- `--task-ids` accepts upstream IDs, directory names or fully qualified Harbor names. It searches all splits unless `--split` is explicit. `--limit` applies after selection in benchmark order.
- `--list` prints tab-separated directory name, specification ID, upstream split, target count and reference availability. List every exclusion from `verified` with `uv run --frozen tlaps-bench --split all --list | awk -F '\t' '$5 == "-" {print $2}'`.
- For offline generation, use `--repo-path /path/to/TLAPS-Bench --no-oracles`. This skips the public proof downloads and omits `solution/`. Docker's initial image build still needs network access.
- `--oracle-dir DIR` checks `DIR/<spec-id>` first, then `DIR/<spec-id-without-.tla>/agent/solution.tla`. A local proof takes precedence over the catalog. Use `--require-oracles` to reject missing references. Run the oracle to establish correctness of supplied proofs. The `verified` selection stays fixed even if a local directory contains additional proofs.
- `--check-timeout` changes the base checker budget. Keep the default 600 seconds for comparable results.

### Prepare a local registry snapshot

Run from `src/tlaps-bench/` with a fresh output directory. This example prepares the verified subset. Check permissions for the referenced proofs before distribution.

```bash
OUT="$PWD/../../datasets/tlaps-registry"
uv run --frozen tlaps-bench --split verified --require-oracles --output-dir "$OUT"
harbor init -d specular-org/tlaps-bench -o "$OUT" --author "Qian Cheng" --author "Jackson Clark" \
  --description "TLAPS-Bench by Qian Cheng et al. Verified subset at 39b334f9. Adapter by Jackson Clark. Model parity pending."
cp src/tlaps_bench/metric.py "$OUT/metric.py"
harbor dataset add "$OUT/metric.py" --to "$OUT"
# Harbor 0.32 generates a placeholder dataset version. Drop it before submission.
sed -i '/^version = /d' "$OUT/dataset.toml"
```

Check the task names and content digests in `dataset.toml`. Include the metric as a dataset file so Harbor can load it from the registry. Local directory runs still require the YAML to activate the metric. Keep `version = "1.0"` in each task's `task.toml`. Dataset tags such as `verified` and `parity` are assigned at publication.

## Comparison with Original Benchmark (Parity)

**Model parity is pending.** The original benchmark supports Codex, so this is Harbor's compatible-agent scenario. The proposed sample takes the first current module at each distinct target count in benchmark order. It covers 1, 2, 5, 6, 9 and 15 targets, for 38 total. It omits etcd Raft, low-level ZooKeeper and MongoDB. Use this sample to compare implementations. Its scores cannot stand in for the full current benchmark.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
| --- | --- | --- | ---: | --- | --- | --- |
| Pending | Pending | Proof-unit score (pass@1) | 0 | 6 proposed | Pending | Pending |

### Reproduce checker comparisons without a model

To reproduce the mixed-score check, set `TLAPS_BENCH_REPO` to the clean checkout below, set `TLAPS_TEST_HARBOR=1` and run the [end-to-end test](tests/test_harbor.py) as shown under Installation. It verifies submitted bytes, Harbor's reported metric, upstream scoring and rejection of inconsistent evidence.

From the adapters repository root, run the local jobs above and use a clean checkout of the original evaluator. The replay script reconstructs each workspace using the upstream dependency loader and the submitted artifact. It runs the original Python CLI in the same tools image, invokes the original grader parser and compares the trusted IDs and counts for every module. A mismatch causes a nonzero exit. The two paths share the solver toolchain.

```bash
UPSTREAM="$PWD/tmp/TLAPS-Bench"
git clone https://github.com/specular-org/TLAPS-Bench.git "$UPSTREAM"
git -C "$UPSTREAM" checkout --detach 39b334f93981b359da8388a7422cc736f26368f6
uv run --project "$UPSTREAM" --frozen python src/tlaps-bench/tests/replay_upstream.py \
  --tasks datasets/tlaps-bench-verified --job-dir jobs/tlaps-oracle --output-dir tmp/replay-oracle
uv run --project "$UPSTREAM" --frozen tlaps-bench score tmp/replay-oracle
uv run --project "$UPSTREAM" --frozen python src/tlaps-bench/tests/replay_upstream.py \
  --tasks datasets/tlaps-bench --job-dir jobs/tlaps-empty --output-dir tmp/replay-empty
uv run --project "$UPSTREAM" --frozen tlaps-bench score tmp/replay-empty

# Include retired and next modules in the negative control
uv run --project src/tlaps-bench --frozen tlaps-bench --split all --no-oracles \
  --repo-path "$UPSTREAM" --output-dir tmp/catalog-nop
harbor run -c src/tlaps-bench/run_tlaps-bench.yaml -p tmp/catalog-nop -a nop -n 2 \
  --job-name tlaps-catalog-nop
uv run --project "$UPSTREAM" --frozen python src/tlaps-bench/tests/replay_upstream.py \
  --tasks tmp/catalog-nop --job-dir jobs/tlaps-catalog-nop --output-dir tmp/replay-catalog
uv run --project "$UPSTREAM" --frozen tlaps-bench score tmp/replay-catalog
```

| Local diagnostic | Modules | Harbor trusted / total | Upstream replay | Complete modules |
| --- | ---: | ---: | ---: | ---: |
| No-op, current | 9 | 0/57 | 0/57 | 0 |
| No-op, entire catalog | 125 | 0/315 | 0/315 | 0 |
| Cantor1 and deliberately partial AddTwo | 2 | 2/3 | 2/3 | 1 |
| Short timeout on FLASH | 1 | 0/15 | 0/15 | 0 |

The primary runs used Harbor 0.32.0. The mixed-score test also passed on 0.23.0 and 0.27.0. The timeout test used `--check-timeout 1` on FLASH, scaled to three seconds. Both paths kept all 15 targets in the denominator. These checks validate scoring and artifact transfer. They do not measure model performance.

### Proposed matched runs

Coordinate the model snapshot, repetitions, budget and credentials with the Harbor team first. Check the current Harbor checkout and pin its commit for the cohort. Use a disposable checkout at `$UPSTREAM` as above. Preview both selections without inference.

```bash
uv run --project src/tlaps-bench --frozen tlaps-bench --split parity --no-oracles
uv run --project src/tlaps-bench --frozen tlaps-bench --split parity --list | cut -f2 > tmp/tlaps-parity.txt
LIST="$PWD/tmp/tlaps-parity.txt"
(cd "$UPSTREAM" && uv run --frozen tlaps-bench run --mode proof-from-scratch \
  --backend codex --task-list "$LIST" --jobs 1 --timeout 28800 --check-timeout 600 \
  --check-cpus 8 --infra-retries 0 --max-continuations 0 --dry-run)
```

Upstream installs an unpinned Codex. In a separate worktree, apply the [Codex launch patch](codex-parity.patch) for API-key-based comparisons. It pins Codex 0.180.0, aligns `CODEX_HOME` and enables the same `--skip-git-repo-check` and `--enable unified_exec` options as Harbor. The original usage wrapper retains explicit `-C /workspace` and `-o` logging. The patch leaves the benchmark, prompt and verifier unchanged.

In an offline Cantor1 smoke test, a scripted local endpoint supplied an existing proof to each CLI. Changing `CODEX_HOME` changed a Codex context message. With the patch, all four requests agreed on the recorded message hashes, instructions, tool schemas and inference settings. Both agents ran a local check and called the MCP checker, and both graders returned 1/1. This exercised the original workspace builder and backend in the adapter's tools image. It did not use a live model or run the entire upstream orchestrator.

Before collecting scores, compare the actual installs, launch commands, provider access, tools, prompts, retry and timeout policies, and version logs. Use the same exact dated model ID in `MODEL` on both sides.

```bash
MATCHED="$PWD/tmp/tlaps-codex-upstream"
git -C "$UPSTREAM" worktree add --detach "$MATCHED" 39b334f93981b359da8388a7422cc736f26368f6
git -C "$MATCHED" apply --check "$PWD/src/tlaps-bench/codex-parity.patch"
git -C "$MATCHED" apply "$PWD/src/tlaps-bench/codex-parity.patch"

# These commands run the model and may incur charges
: "${OPENAI_API_KEY:?Set the approved provider key}" "${MODEL:?Set the agreed model snapshot}"
(cd "$MATCHED" && uv run --frozen tlaps-bench run --mode proof-from-scratch \
  --backend codex --model "$MODEL" --reasoning-effort high --task-list "$LIST" \
  --jobs 1 --timeout 28800 --check-timeout 600 --check-cpus 8 \
  --infra-retries 0 --max-continuations 0)

harbor run -c src/tlaps-bench/run_tlaps-bench.yaml -p datasets/tlaps-bench-parity \
  -a codex -m "openai/$MODEL" --agent-kwarg version=0.180.0 \
  --agent-kwarg config=src/tlaps-bench/codex.toml --agent-kwarg reasoning_effort=high -n 1
```

Start with a 5–10 task sanity check on both sides, then one full paired run, then three runs per side if agreed. For the full current set use `--task-list current` and `-p datasets/tlaps-bench`. Compare `tlaps-bench score <run-directory>` with Harbor's `proof_unit_score`. Retain each attempt and investigate errors before aggregating. Record raw per-run scores, mean ± sample SEM and whether the two raw score ranges overlap in [parity_experiment.json](parity_experiment.json) and this table.

## Notes & Caveats

- **Oracle coverage.** The upstream [retired-problems section](https://github.com/specular-org/TLAPS-Bench/blob/39b334f93981b359da8388a7422cc736f26368f6/README.md#retired-problems-proofs-available) offers additional proofs on request. The [reference catalog](src/tlaps_bench/references.json) uses proof and helper spans from pinned public sources for 67 modules, plus eight checksum-pinned [public proof bundles](https://github.com/specular-org/tlaps-bench-website/tree/b940d58ecdd379a612793648ae14bf0f6dca636b/proofs). Generated bundle references have a `solution/NOTICE`. The current set has a reference only for FLASH. Public CahillSSI and OpenAddressing candidates exceeded the standard budgets here. Tasks without complete references omit `solution/` and are excluded from oracle claims.
- **Proof adaptations.** Some sources use older SMT syntax, omit steps or depend on stripped helpers. The generator renders proof bodies and helpers into the original editable regions. The catalog lists substitutions such as bounded `SMTT("r30")` and [additional proof steps](src/tlaps_bench/helpers). For example, the Bakery proofs establish preservation separately for each action. An early oracle run exposed a prover timeout in an Ivy broadcast helper. The revised reference proves that step in smaller pieces and selects explicit provers for other helper steps. All versions use the same theorem statements, prompt and grading rules.
- **Scoring.** The pinned [scorer](https://github.com/specular-org/TLAPS-Bench/blob/39b334f93981b359da8388a7422cc736f26368f6/src/evaluator/score.py#L218-L249) reports trusted proof-unit coverage first. Some upstream documentation still describes the module pass rate. Both metrics are exposed here. Harbor's ordinary mean of task rewards weights each module equally, so use the YAML or the standalone metric for the upstream primary score. Genuine checker timeouts keep the full denominator. Missing or malformed checker evidence produces a fallback zero with no counts and must be investigated as an excluded result.
- **Limits.** The agent gets 28,800 seconds. The checker gets eight CPUs and `ceil(base × min((n + 3) / 4, 3))` seconds for a module with `n` targets. Harbor allows 60 additional seconds to start the checker and collect results. This allowance does not change its proof budget. The adapter uses single attempts. It does not reproduce upstream continuation runs, usage-accounting wrappers or pause/resume orchestration.
- **Isolation.** Harbor manages setup and network policy. Agent execution denies general network access and permits the configured inference endpoint on Harbor 0.32. Grading runs offline. The Docker image uses upstream's locked Linux x86-64 tools on amd64. On arm64 it builds TLAPM, Zenon and translate from the pinned TLAPM commit with Dune 3.14, builds Z3 4.8.9, and runs the bundled x86-64 LS4 and Isabelle/PolyML binaries under QEMU. The Arm launcher supplies a content digest for check sessions because the upstream Linux platform lock covers x86-64 only. Timings can differ across architectures. Local runtime checks used arm64. The amd64 Dockerfiles passed BuildKit checks and still need native runtime validation.
- **Licensing.** Generated tasks include the upstream [MIT license](https://github.com/specular-org/TLAPS-Bench/blob/39b334f93981b359da8388a7422cc736f26368f6/LICENSE) and [third-party notices](https://github.com/specular-org/TLAPS-Bench/blob/39b334f93981b359da8388a7422cc736f26368f6/NOTICE). Confirm redistribution permissions for public leaderboard proofs before publishing any dataset or logs containing them. No license for those bundles was evident at the pinned website revision.

## Installation / Prerequisites

- Python 3.12 or later, [uv](https://github.com/astral-sh/uv), Git for local snapshots, Docker Engine with Compose v2 and BuildKit, and [Harbor](https://github.com/harbor-framework/harbor/tree/5614fa3e0cc3614c2760bed39c090e84d9872096).
- Prefer Linux amd64 and one concurrent trial. Budget eight CPUs and 96 GiB per job for Isabelle-heavy workloads. Allow room for the toolchain, build cache and trial logs. Arm's first build compiles native backends and can take many minutes.
- No provider key is needed for generation, oracle, no-op or checker replay. The initial Docker build downloads locked benchmark inputs and solver artifacts as well as system packages.

```bash
uv tool install 'harbor==0.32.0'
cd src/tlaps-bench
uv sync --frozen
uv run --frozen python -m unittest discover -s tests -v
# Set UPSTREAM to the pinned checkout described above. Run all tests,
# including the Docker grader, agent self-check, MCP and Harbor CLI replay.
TLAPS_BENCH_REPO="$UPSTREAM" TLAPS_TEST_DOCKER=1 TLAPS_TEST_HARBOR=1 \
  uv run --frozen python -m unittest discover -s tests -v
```

## Troubleshooting

- If an oracle is missing, inspect `--list`, use `--split verified --require-oracles`, or generate a selected cohort with a local proof directory. Regenerate previously created tasks with `--overwrite` when changing settings.
- If a build fails, verify Docker access to GitHub release assets and package mirrors. Check the SHA-256 failure before retrying. Keep the toolchain lock intact.
- If a proof scores zero, inspect `verifier/test-stdout.txt`, `verifier/check.result`, `verifier/module_result.json` and the transferred artifact. Keep all fixed text byte-identical. A local range check can succeed before every dependency is trusted.
- Compare `scored_modules` with the number of expected modules. Harbor 0.32 removes invalid rewards before invoking its live metric, so `excluded_modules` in the live output can undercount missing trials. The standalone `--job-dir` command includes those exclusions. Inspect trial results and verifier logs before reporting scores. Check Docker memory and disk limits and reduce concurrency before diagnosing a checker timeout.

## Citation

```bibtex
@misc{cheng2026tlapsbench,
  title         = {{TLAPS-Bench}: Formally Proving Correctness of Real-World System Specifications with {TLA+} Proof System},
  author        = {Cheng, Qian and Tang, Ruize and Pial, Saad Mohammad Rafid and Cai, Zhizhen Cathy and
                   Su, Yiming and Clark, Jackson and Thahmid, Munim and Sukanya, Mahdiya Rahman and
                   Newcombe, Chris and Konnov, Igor and Merz, Stephan and Sun, Xudong and
                   Demirbas, Murat and Huang, Yu and Kuppe, Markus Alexander and Xu, Tianyin},
  year          = {2026},
  eprint        = {2611.02849},
  archivePrefix = {arXiv},
  primaryClass  = {cs.AI},
  url           = {https://arxiv.org/abs/2611.02849}
}
```

## Authors & Contributions

TLAPS-Bench was created by Qian Cheng and coauthors listed above. The adapter uses their benchmark, checker, proof libraries and agent instructions. The original TLA+ specifications and source proofs are credited in the upstream notices.

Harbor adapter and integration tests by Jackson Clark (jackson.clark@snorkel.ai).
