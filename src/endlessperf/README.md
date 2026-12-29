# EndlessPerf 1.0 for Harbor

## Overview

Generate the 46 tasks in the [EndlessPerf 1.0 release](https://github.com/cogito233/EndlessPerf-Preview/tree/2ae6429f2c78a23a2211d3e39ff6b4441ecba71f) and evaluate repository patches with the upstream CPB harness on a local Linux Docker host.

## What is EndlessPerf?

[EndlessPerf](https://tychoresearch.github.io/endlessperf/) measures how much faster an agent can make real software while preserving its behavior. The release covers 34 API tasks and 12 end-to-end tasks across 43 repositories and nine languages. A score of 1000 corresponds to the repaired human reference. Scores are uncapped.

## Adapter Features

- Uses the published task IDs in `results/cells46.json` and copies each `problem.md` verbatim.
- Builds the offline agent workspace from the upstream Dockerfile and visible files. The adapter filters the context itself and omits the upstream `.dockerignore` so Docker can copy `workloads/visible`. Harbor supplies the solution only to the oracle.
- Selects the six Human-Fixed replacements and the other 40 original reference patches.
- Exports the diff against the original base, including new files and committed changes. The custom Harbor verifier runs CPB on the host in fresh containers. Hidden tests, 139 hidden workloads and the four-seed corpora for 43 tasks stay outside the agent build context.
- Reports correctness and the speed ratio separately. The metric uses the geometric mean of the ratios across all tracks. An incomplete run reports counts only.

## Generated Task Structure

```text
datasets/endlessperf/<task-id>/
  task.toml
  instruction.md
  environment/
    Dockerfile
    docker-compose.yaml
    build.sh
    test.sh
    workloads/visible/
  solution/
    reference.patch
    solve.sh
  tests/
    test.sh
```

Some tasks also include public build dependencies such as lockfiles or source slices.

## Run Evaluation / Harness

The proposed registry name is `endlessperf/endlessperf@v1.0`. During development, generate local tasks as described below. Run from `src/endlessperf` with the supplied job file so Harbor loads the verifier and metric.

```bash
uv run harbor run -c run_endlessperf.yaml
ENDLESSPERF_EXPECTED_TASKS=1 uv run harbor run -c run_endlessperf.yaml -i '*c-t1-cjson-001'
```

Harbor drops trials without rewards before calling the metric. By default the metric expects one result for each of the 46 tasks. For an intentional subset, set `ENDLESSPERF_EXPECTED_TASKS` to the number of tasks **selected before execution**. Only a complete timed subset gets a `subset_score`. A patch graded zero counts as a completed trial. If every trial fails to return a reward, check Harbor's exception counts.

The job defaults to one oracle trial at a time. Set `verifier.kwargs.timed` to `false` for build, unit tests, hidden tests and Frozen Fuzz only. Timing adds the Human-Fixed arm, hidden workload measurements and the upstream end-to-end tail latency check. Use a dedicated physical host with the task CPU sets available, or configure an eight-core AMD slot, sibling offset and build CPUs in the YAML.

## Usage: Create Task Directories

```bash
cd src/endlessperf
uv sync --locked
uv run endlessperf --output-dir datasets/endlessperf
uv run endlessperf --output-dir datasets/subset --task-ids c-t1-cjson-001 go-t2-caddy-001
uv run endlessperf --output-dir datasets/subset --limit 1 --overwrite
uv run python -m unittest discover -s tests
```

The first invocation fetches the pinned public Git revision. For offline generation use `--source /path/to/EndlessPerf-Preview`. Set the same path as `verifier.kwargs.source` for offline verification and `ENDLESSPERF_SOURCE` for the tests. The adapter exports the pinned tree, ignoring local edits.

## Comparison with Original Benchmark (Parity)

Model parity is pending for this revision.

| Agent | Model | Metric | Runs | Dataset Size | Original | Harbor |
|---|---|---|---|---|---|---|
| Pending | Pending | EndlessPerf score | 0 | 46 | Pending | Pending |

The following commands reproduce release validation and the Harbor oracle job. They do not invoke a paid model.

```bash
uv run python -m unittest discover -s tests
uv run harbor run -c run_endlessperf.yaml
```

To compare a single patch, use the same base, candidate diff, repaired reference and CPU allocation for both runs. Run the upstream [corpus engine](https://github.com/cogito233/EndlessPerf-Preview/blob/2ae6429f2c78a23a2211d3e39ff6b4441ecba71f/fuzz/engine/corpus_engine.py) with the same frozen seeds and digests. Compare arm statuses, workload results and the reference ratio with Harbor's verifier output. For model parity, match the agent version, model snapshot, prompts, budgets and host configuration across both runs.

## Notes & Caveats

The standalone in-container `tests/test.sh` runs public build and unit tests only. Use the job YAML for EndlessPerf evaluation. The agent container runs with Docker networking disabled. An installed coding agent needs its tools and model transport provisioned separately. The verifier launches sibling containers on the host. No Docker socket is mounted into the agent.

The scorer uses a same-session reference on successful trials. Standard failures use the same-session reference when available. Missing patches, Frozen Fuzz failures and failures without a measured reference use the published Human-Fixed task anchor. Infrastructure errors remain missing. The three tasks without a frozen corpus are libvips, Okio and Ktor 001.

## Installation / Prerequisites

Linux, Python 3.12, uv, Git, Bash, unzip, Docker Engine and Docker Compose. The project locks Harbor 0.31.0. Image builds need access to upstream package and repository hosts. CPB uses host CPU affinity and Docker on the same machine.

## Troubleshooting

For a build failure, inspect the trial log and verify that Docker can pull the upstream base image. Regenerate previously exported tasks after updating the adapter. On zlib, the verifier omits the build script's root `.cpb_configured` marker so the clean replay runs configure. For a verifier error, inspect `verifier/engine.log` and `verifier/cpb.json`. If the release revision changes, regenerate the tasks in a fresh directory.

## Citation

EndlessPerf Team. [EndlessPerf technical report](https://tychoresearch.github.io/endlessperf/assets/endlessperf-tech-report.pdf), 2026.

```bibtex
@misc{endlessperf2026,
  title = {EndlessPerf: Evaluating Repository-Level Code Optimization Beyond Historical Human PRs},
  author = {{EndlessPerf Team}},
  year = {2026},
  url = {https://tychoresearch.github.io/endlessperf/}
}
```

## Authors & Contributions

The EndlessPerf team developed the benchmark, reference patches and evaluation harness. [Zixuan Ma](https://github.com/zixuanma-tech) contributed the Harbor adapter.
