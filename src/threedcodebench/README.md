## 3DCodeBench → Harbor Adapter

## Overview

3DCodeBench evaluates whether vision-language-model agents can act as procedural 3D modelers: given a reference description of an object, the model writes **Blender 5.0 Python** that builds the object as a mesh. The benchmark covers **212 object categories** drawn from the Infinigen procedural generators (furniture, tableware, plants, corals, creatures, …), one canonical instance per category (`<Category>_seed0`), each with a human-reviewed caption and a ground-truth Blender factory script.

This adapter targets the benchmark's **coding-agent, text-to-3D setting** (`tasks/coding_agent/` upstream, paper §4.3 / Table 2): the agent works in a sandbox with Blender available, writes `<Category>_seed0.py`, may execute and fix it, and is scored by re-executing its script independently.

- **Tasks:** 212 (all 3DCodeBench text-to-3D instances; 1 task per upstream instance, no exclusions).
- **Provenance:** paper [arXiv:2606.01057](https://arxiv.org/abs/2606.01057); code [gaoypeng/3dcodebench](https://github.com/gaoypeng/3dcodebench) pinned at `42c7780`; data [YipengGao/3DCode](https://huggingface.co/datasets/YipengGao/3DCode) folder `3DCodeBench/` pinned at revision `b9ebb35`. License: MIT.
- **Main adaptation choices:** the prompt is the upstream coding-agent prompt with only the working directory and Blender path substituted. Scoring calls the upstream render, export, Chamfer, SigLIP-2 and Uni3D scorers verbatim, so every metric in the paper's coding-agent table (Table 2) is reported; SigLIP-2 and Uni3D run on CPU. One upstream reference script with a crash bug (`FanCoral_seed0`) is patched (see Notes & Caveats). The image-to-3D track and the single-shot / multi-turn LLM tracks are not part of this adapter.

## What is 3DCodeBench?

3DCodeBench ([project page](https://3dcodebench.com), [paper](https://arxiv.org/abs/2606.01057)) benchmarks VLMs as procedural 3D modelers that translate text or image references into code for 3D modeling software. Procedural code yields deterministic, editable, engine-ready assets, but writing it requires fluency with Blender's Python API and code-level geometric reasoning. The paper evaluates 12 VLMs in single-shot, multi-turn (traceback feedback), and coding-agent settings (Claude Code, Codex CLI, Gemini CLI, Antigravity), and complements automatic metrics with a human-preference arena (3DCodeArena).

Upstream metrics: **executability** (script runs in Blender 5.0 without an exception, leaves at least one mesh, and the 4 reference views render), image-grounded similarity (**SigLIP-2**, DINOv3), 3D-shape metrics (**Chamfer distance** on exported GLBs, **Uni3D**), LLM-as-judge, and arena Elo. The coding-agent table (Table 2) reports the four in bold: executability, SigLIP-2 text-image similarity, Uni3D 3D-3D similarity, and Chamfer distance, the last three as conditional means over each run's successful tasks.

## Adapter Features

- **Pinned, automatic data management:** `main.py` downloads the pinned HF revision of `3DCodeBench/` and shallow-fetches the pinned upstream commit (or uses local copies via `--benchmark-dir` / `--upstream-dir`).
- **Stable task ids:** `ArmChair_seed0` → `armchair-seed0`; registry names `3dcodebench/<task-id>`.
- **Agent environment (`environment/Dockerfile`):** Ubuntu 24.04 + official Blender 5.0.0 Linux build (`blender` on `PATH`, `blender-python` for its bundled Python), plus `scipy`, `shapely`, `trimesh`, `scikit-image` in Blender's Python (scipy is allowed by the prompt; the reference factories import the others). CPU only; no GPU needed.
- **Upstream-faithful prompt:** `instruction.md` is the upstream `run_codex_agent.sh` prompt (agent-neutral wording) with `$WORK_DIR` → `/workspace`, `$BLENDER` → `blender`, and the 600 s time budget.
- **Isolated grading (`tests/Dockerfile`):** `[verifier] environment_mode = "separate"` with its own grading image: the same Blender layers as the agent image plus CPU PyTorch, `transformers`, `timm`, `open_clip_torch`, the Uni3D point encoder (pinned commit) and the SigLIP-2 / Uni3D weights (pinned Hugging Face commits, loaded offline). The agent's sandbox never contains these models. Only the agent's `/workspace/<Instance>.py` (and the optional `.agent_done` sentinel) are carried over as artifacts, so changes the agent made to its own sandbox cannot affect scoring. Inside the grader, the hidden reference is baked first and then made readable by root only, and the agent's script runs without network access, as an unprivileged account that cannot read the reference or write `/logs/verifier` (see Notes & Caveats). The instance name reaches `test.sh` through `[verifier] env` in `task.toml`; under `tests/`, only `reference/<Instance>.py` and `reference/<Instance>.txt` differ between tasks (see Notes & Caveats). A grader-internal error (including a crash of the model step) writes no reward, so it shows up as a failed trial rather than a score of 0.
- **Upstream-faithful scoring:** `tests/evaluate.py` copies the agent's script and runs the upstream code from `tests/upstream/` unmodified:
  1. `core/render.py` (CYCLES, 64 spp, 512 px, 600 s cap) → **executability** = `render_log.json` status `OK`; this is the reward (`reward.txt`, 0/1).
  2. `core/export_glb.py` (600 s cap) for the agent's script and for the hidden reference script.
  3. `metrics/shape_chamfer.py` functions (8192 points, unit-sphere normalisation, min over 4 yaws) → `cd`, `cd_yawmin`.
  4. `tests/neural_metrics.py`, which calls the functions of `metrics/text_image_similarity.py` (SigLIP-2 so400m-patch16-naflex; cosine between the caption and each of the 4 renders, averaged) → `siglip2_text_image`, and of `metrics/shape_uni3d.py` (Uni3D-Giant on 8192 points; cosine between generated and reference embeddings) → `uni3d_3d_3d`.

  All values go to `/logs/verifier/metrics.json`. Agent-produced GLBs or renders are never used, matching upstream's "bake the produced `.py` independently".
- **Oracle:** the ground-truth factory script for the instance.
- **Aggregation:** `aggregate_metrics.py` computes the Table 2 metrics for one or more job directories: executability, plus conditional and penalized means of Chamfer distance, SigLIP-2 and Uni3D, and mean ± sample SEM across runs.

## Generated Task Structure

```
datasets/threedcodebench/
├── armchair-seed0/
│   ├── task.toml                       # name = "3dcodebench/armchair-seed0"
│   ├── instruction.md                  # upstream coding-agent prompt for ArmChair_seed0
│   ├── environment/
│   │   └── Dockerfile                  # Ubuntu 24.04 + Blender 5.0.0
│   ├── solution/
│   │   ├── solve.sh                    # copies the reference script into /workspace
│   │   └── ArmChair_seed0.py           # ground-truth factory script
│   └── tests/
│       ├── Dockerfile                  # grading image: Blender + CPU SigLIP-2 / Uni3D
│       ├── test.sh                     # runs evaluate.py with Blender's Python
│       ├── evaluate.py                 # render → export → Chamfer → neural metrics; writes reward.txt + metrics.json
│       ├── neural_metrics.py           # SigLIP-2 text-image and Uni3D 3D-3D similarity
│       ├── reference/
│       │   ├── ArmChair_seed0.py       # hidden reference (Chamfer / Uni3D target)
│       │   └── ArmChair_seed0.txt      # caption (text side of SigLIP-2)
│       └── upstream/                   # render.py, export_glb.py, shape_chamfer.py,
│                                       # text_image_similarity.py, shape_uni3d.py (verbatim)
└── ...                                 # 212 task directories
```

Adapter code layout:

```
src/threedcodebench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── aggregate_metrics.py
├── pyproject.toml
├── run_threedcodebench.yaml
└── src/threedcodebench/
    ├── __init__.py
    ├── adapter.py                      # ThreeDCodeBenchAdapter
    ├── main.py
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/Dockerfile
        ├── solution/solve.sh
        └── tests/{Dockerfile,test.sh,evaluate.py,neural_metrics.py}
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset is published:

```bash
# Oracle (reference solutions)
harbor run -d 3dcodebench/3dcodebench

# A coding agent
harbor run -d 3dcodebench/3dcodebench -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

```bash
# From the adapters repository root, after generating datasets/threedcodebench
harbor run -c src/threedcodebench/run_threedcodebench.yaml

# Or with a locally prepared dataset path
harbor run -p datasets/threedcodebench -a <agent_name> -m "<model_name>"

# Resume a previously started job
harbor job resume -p /path/to/jobs/<job_name>
```

The YAML defaults to the oracle agent; commented blocks show `claude-code` and `codex`. The job summary shows the mean reward (executability); all Table 2 metrics for a finished job:

```bash
python src/threedcodebench/aggregate_metrics.py jobs/<job_name> --expected-tasks 212
```

### Running Individual Trial

```bash
harbor trial start -p datasets/threedcodebench/armchair-seed0
harbor trial start -p datasets/threedcodebench/armchair-seed0 -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

```bash
cd src/threedcodebench
uv sync
uv run threedcodebench --output-dir ../../datasets/threedcodebench
```

Available flags:
- `--output-dir` — where tasks are written (default: `datasets/threedcodebench` at the repo root)
- `--split` — `full` (default, all 212 tasks) or `parity` (the 50-task parity subset, see Parity)
- `--limit` — generate only the first N tasks (sorted by upstream instance name)
- `--overwrite` — overwrite existing task directories
- `--task-ids` — only these tasks; accepts Harbor ids (`armchair-seed0`) or upstream ids (`ArmChair_seed0`)
- `--benchmark-dir` — use a local copy of the HF `3DCodeBench/` folder instead of downloading
- `--upstream-dir` — use a local checkout of `gaoypeng/3dcodebench` instead of fetching the pinned commit

## Comparison with Original Benchmark (Parity)

**Status: oracle verified, scorers checked against the paper, parity on a 50-task subset with 5 runs per side; all four Table 2 metrics match.**

**Oracle.** Harbor `0.27.0`, local Docker, separate verifier container without network access, with the current grader (see Notes & Caveats), 8 concurrent trials: 212/212 tasks pass (executability 1.000) with no trial errors. Against the reference, the oracle gets:

- Chamfer distance (yaw-min, conditional) 0.0011 over the 211 tasks with a valid reference mesh.
- Uni3D 3D–3D 0.986 over the same 211 tasks. It is not exactly 1 because the two GLBs are point-sampled independently, and some references are not bit-for-bit deterministic.
- SigLIP-2 0.153 over all 212 tasks.

Two earlier full runs, graded before the network was closed, gave Chamfer 0.0007 and 0.0008, Uni3D 0.987 and SigLIP-2 0.153. The Chamfer difference comes from `TableCoral`, whose reference is not deterministic (see Notes & Caveats): without it, all three runs give 0.0006. The oracle job in the parity artifacts is the second of the earlier runs.

**Scorer check against Table 2.** Upstream publishes the scripts its coding agents wrote (HF `YipengGao/3DCode`, `3DCodeBench_ModelLogs/data/text_to_3D_agent.parquet`). The 212 GPT-5.4 mini + Codex CLI scripts were placed as the task solutions and run through the full Harbor pipeline: separate verifier, CPU models, `aggregate_metrics.py`. No model calls are involved, so this checks scoring only.

| Metric | Paper, Table 2 (GPT-5.4 mini, Codex CLI) | Harbor re-score of the same scripts |
|--------|------------------------------------------|-------------------------------------|
| Executability | 1.000 | 1.000 (212/212) |
| SigLIP-2 text-image (conditional) | 0.154 | 0.155 (n = 212) |
| Uni3D 3D–3D (conditional) | 0.450 | 0.444 (n = 211) |
| Chamfer distance (conditional) | 0.072 | 0.072 (`cd_yawmin`, n = 211) |

The remaining differences come from CPU instead of GPU inference, per-task sampling seeds and re-baked reference GLBs (see Notes & Caveats).

**Parity.** Both sides ran Codex CLI `0.171.0` with `gpt-5.4-mini` (model-default reasoning) through the same OpenAI-compatible endpoint, with the upstream prompt and a 600 s agent budget, 4 tasks at a time, with both sides running at the same time.
- **Original side:** upstream's `tasks/coding_agent/run_codex_agent.sh`, unchanged except that the Blender path is read from `$BLENDER`. It runs in a container on the same Ubuntu 24.04 / Blender 5.0.0 base as the Harbor task image. Scoring uses upstream's `core/render.py`, `core/export_glb.py` and `metrics/*.py`, with the same CPU models and 600 s caps as the Harbor verifier.
- **Harbor side:** Harbor's built-in `codex` agent.

All four Table 2 metrics are reported as mean ± sample SEM over 5 runs. Executability alone is close to saturated for coding agents in the paper (0.986–1.000), so the three similarity metrics carry most of the signal.

**Subset.** Parity ran on 50 of the 212 tasks (23.6%), drawn at random from the task ids sorted by name:
- the first 20 with `random.Random(0).sample(ids, 20)`, the initial sample;
- 30 more with `random.Random(1).sample(rest, 30)` from the remaining 192, which extended it to 50.

`uv run threedcodebench --split parity` generates exactly these tasks; the list is in `src/threedcodebench/parity.py`.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| codex@0.171.0 | gpt-5.4-mini | executability | 5 | 50 (23.6%) | 1.0000 ± 0.0000 | 0.9960 ± 0.0040 |
| codex@0.171.0 | gpt-5.4-mini | SigLIP-2 text-image (conditional) | 5 | 50 (23.6%) | 0.1441 ± 0.0021 | 0.1433 ± 0.0024 |
| codex@0.171.0 | gpt-5.4-mini | Uni3D 3D–3D (conditional) | 5 | 50 (23.6%) | 0.4002 ± 0.0036 | 0.3900 ± 0.0147 |
| codex@0.171.0 | gpt-5.4-mini | Chamfer distance, `cd_yawmin` (conditional, lower is better) | 5 | 50 (23.6%) | 0.0723 ± 0.0032 | 0.0713 ± 0.0009 |

Per-run scores and the matching criterion (the run-score ranges of the two sides overlap):

| Metric | Original runs | Harbor runs | Ranges overlap |
|--------|---------------|-------------|----------------|
| Executability | 1.000, 1.000, 1.000, 1.000, 1.000 | 1.000, 1.000, 1.000, 0.980, 1.000 | yes |
| SigLIP-2 | 0.1406, 0.1411, 0.1418, 0.1454, 0.1517 | 0.1452, 0.1475, 0.1438, 0.1340, 0.1461 | yes |
| Uni3D | 0.4055, 0.4004, 0.3940, 0.3908, 0.4103 | 0.3894, 0.3876, 0.3915, 0.3442, 0.4370 | yes |
| CD (`cd_yawmin`) | 0.0772, 0.0691, 0.0822, 0.0689, 0.0642 | 0.0704, 0.0702, 0.0745, 0.0695, 0.0718 | yes |

All Harbor runs are scored with the current grader, which isolates the agent's script (see Notes & Caveats). Runs 4–5 ran with it; runs 1–3 ran before it and were re-scored with it. As executed, Harbor runs 1–3 scored:
- SigLIP-2 0.1455, 0.1476, 0.1438;
- Uni3D 0.3880, 0.3877, 0.3945;
- CD 0.0712, 0.0692, 0.0745.

With those values all four ranges still overlap; the Harbor means become SigLIP-2 0.1434 ± 0.0024, Uni3D 0.3903 ± 0.0147 and CD 0.0712 ± 0.0010.

**Runs.**
- **Schedule:** runs 1–3 (2026-11-23) were each executed as two jobs (20 tasks, then the other 30), because the subset was extended from 20 to 50 tasks. Runs 4–5 (2026-12-17) were one 50-task job each. They were added after review because SigLIP-2 missed with three runs (see below).
- **Completion:** all 500 agent runs finished within the 600 s budget and wrote `.agent_done`. Every script was executable except Harbor run 4's `LeafHeart_seed0`, which does not finish rendering within 600 s, in the run and when re-scored. The other runs' scripts for that task render in 2–8 s.
- **Re-run trials:** two Harbor trials failed before their agent started and were re-run with `harbor jobs resume`:
  - run 2, `leafheart-seed0`: `AgentSetupTimeoutError`, because the Codex install took over 360 s while 16 trials were starting at once;
  - run 5, `fruitpineapple-seed0`: `NonZeroAgentExitCodeError`, because the download of the nvm installer failed.
- **API retries in runs 4–5:** by then about one request in three to the endpoint got a spurious HTTP 403, while the same key kept working for the others. Codex does not retry a 403.
  - So both sides' API traffic in runs 4–5 went through a small pass-through proxy. It resends a request that gets that 403, which arrives before any response body, and relays everything else unchanged.
  - 29 of 571 Harbor model requests and 25 of 592 original-side ones needed a retry, and none was given up.
  - The Codex logs of both sides show no API errors beyond the WebSocket fallback already seen in runs 1–3.
  - The proxy, its request log and the endpoint probes are in the parity artifacts (`diagnostics/api_retry_proxy/`).
- **Cost:** model calls cost $13.0: $6.54 on the Harbor side and $6.49 on the original side.

**SigLIP-2 after three runs.** With runs 1–3 alone, the SigLIP-2 ranges did not overlap: original 0.1406–0.1418, Harbor 0.1438–0.1476 as executed. The adapter was therefore listed as unmatching until maintainers waived the miss or more runs were made on both sides. Two more runs per side were made, and over five runs all four metrics overlap. The investigation of the three-run gap is kept below because it rules out the scorer and the agent configuration as causes; its numbers refer to runs 1–3. It is split into what it shows about scoring and what it shows about the two agent setups.

*Scoring: the two scorers agree.*
- Both sides score the same text: the 150 scored prompts are byte-identical after stripping whitespace. Both use the same upstream encoding functions and pinned weights.
- Every parity script from both sides was re-scored by the other side's scorer:

  | Scripts | Harbor verifier | Upstream scorer |
  |---|---|---|
  | Harbor agents' 149 | 0.1456 | 0.1456 |
  | Original agents' 150 | 0.1411 | 0.1412 |

  The mean difference between the scorers is below 1e-4, and 263 of 299 scores are identical. The rest differ because some agent scripts use unseeded randomness and build slightly different meshes on each execution. One further Harbor script hit the 600 s render cap in the upstream re-score, under heavy load.
- So the gap lies in the scripts the agents wrote, not in how they are scored. This shows the scorer is correct; it does not show that the two agent setups produce equivalent scripts.

*Agent setups: the same configuration, but not the same directory.*
- Capturing the API requests Codex sends under each side's invocation shows identical model parameters, tool definitions and system prompt. Only the working-directory path differs: in the environment context, the skills root, and the prompt's "Working directory" line.
- Upstream runs the agent inside the repository's results tree, next to the other tasks' outputs, while Harbor uses an empty `/workspace`.
  - Original-side agents looked at parent directories in 57% of runs, against 9% on Harbor.
  - Four of the 150 original runs saw another task's files, which accounts for about 0.0008 of the gap.
  - The original side also mounts upstream's `data/`, which holds the reference scripts, into the agent container, as upstream's harness does. None of the 150 original trajectories read it.
- Harbor's renders are slightly more colourful: their share of coloured pixels is 0.150, against 0.123 on the original side. Within a task, colour explains about a quarter of the SigLIP-2 gap. Neither this nor any other output feature differs significantly per task (paired tests, p ≥ 0.07).

*Size of the difference, five runs.* Paired per-task differences, Harbor minus original, over each task's five-run means. Only tasks with a value in every run on both sides are included.

| Metric | Tasks | Difference | 95% CI | 95% CI relative to the original mean |
|---|---|---|---|---|
| SigLIP-2 | 49 | −0.0015 | [−0.0083, +0.0054] | [−5.7%, +3.7%] |
| Uni3D | 47 | −0.0093 | [−0.0354, +0.0168] | [−8.9%, +4.2%] |
| CD (`cd_yawmin`) | 47 | +0.0010 | [−0.0131, +0.0151] | [−19.0%, +21.8%] |

- **Width:** all three intervals contain zero. The SigLIP-2 interval stays within about 6% of the original mean. The Uni3D and Chamfer intervals stay wide, at about 9% and 22%.
- **The three-run SigLIP-2 gap did not persist:**
  - Over runs 1–3, Harbor's SigLIP-2 averaged 0.1455 against 0.1412 on the original side, a paired difference of +0.0045 (95% CI [−0.0037, +0.0127]). Over runs 4–5 it averaged 0.1401 against 0.1485.
  - The three-run miss came from the original side's three run means falling within 0.0012 of each other: SD 0.0006, where run-to-run variation within tasks implies about 0.0046. An SD that small occurs in about 2% of random run assignments. Over five runs that side's SD is 0.0046, as expected.
- **Harbor's Uni3D runs vary more than within-task variation implies:** SD 0.033, against about 0.018 expected. Run 4 is the lowest of the ten runs and run 5 the highest.
  - Re-scoring both runs' scripts reproduces their scores, with a mean absolute difference of at most 0.003. So the spread lies in the scripts the agents wrote.
  - For example, run 4's `Oven_seed0` builds a scatter of disjoint panels: Uni3D 0.03, against 0.61 in run 5.
- **For scale:** the original harness does not reproduce upstream's own numbers more closely. On the 20 tasks it shares with upstream's published GPT-5.4 mini run, our original-side runs 1–3 score 0.0175 lower in SigLIP-2 (SE 0.0090) than upstream's own run. That gap is larger than the one between Harbor and the original side.

Links:
- Original benchmark: [gaoypeng/3dcodebench](https://github.com/gaoypeng/3dcodebench) at `42c7780`.
- Parity fork (original side): [ZhenbangDu/3dcodebench at `c77ca22`](https://github.com/ZhenbangDu/3dcodebench/tree/c77ca22bf4429a31e64f13c71e8aa6e06c547306) (branch `harbor-parity`).
- Adapter PR: [harbor-framework/adapters#99](https://github.com/harbor-framework/adapters/pull/99).
- Dataset PR: [harbor-framework/harbor-datasets#297](https://github.com/harbor-framework/harbor-datasets/pull/297).
- Parity and oracle artifacts: [ZhenbangDu/threedcodebench-parity, pinned at `a73ede1`](https://huggingface.co/datasets/ZhenbangDu/threedcodebench-parity/tree/a73ede17db5f673b33264fdf93c7f54af6b19c38/adapters/threedcodebench).
  - They include every attempt and the aggregation scripts. Also the post-review oracle, the isolation controls, the re-scores with the current grader, and the retry proxy's records for runs 4–5.
  - This is a personal dataset because the shared `harborframework/parity-experiments` repository is over Hugging Face's file limit ([adapters#129](https://github.com/harbor-framework/adapters/issues/129)).
  - `SHA256SUMS` there lists all 22,566 files; its own SHA-256 is `ca45258697af34cf5b26ee8426d8e14e3968b3e8294caccdf12173e23ce368aa`.
  - To recompute the parity table from the uploaded files, run `python scripts/aggregate_parity_upload.py .` in that folder.

Reproduction:
- **Original side:** the parity fork [ZhenbangDu/3dcodebench, branch `harbor-parity`](https://github.com/ZhenbangDu/3dcodebench/tree/harbor-parity) (commit `c77ca22`, on upstream `42c7780`), directory `harbor_parity/`, with the 50 upstream instance names in `harbor_parity/parity_instances.txt`:
  ```bash
  docker build -f harbor_parity/Dockerfile.agent -t 3dcb-parity-agent:codex-0.171.0 harbor_parity
  docker build -f harbor_parity/Dockerfile.score -t 3dcb-parity-score:1 harbor_parity
  harbor_parity/prepare_data.sh /path/to/3DCodeBench harbor_parity/parity_instances.txt
  export OPENAI_API_KEY=... OPENAI_BASE_URL=...
  harbor_parity/run_agents.sh gpt-5.4-mini harbor_parity/parity_instances.txt runs/r1 4
  harbor_parity/score.sh gpt-5.4-mini harbor_parity/parity_instances.txt runs/r1
  # repeat for runs/r2 to runs/r5, then:
  python3 harbor_parity/summarize.py gpt-5.4-mini runs/r1 runs/r2 runs/r3 runs/r4 runs/r5
  ```
- **Harbor side:**
  ```bash
  (cd src/threedcodebench && uv run threedcodebench --split parity --output-dir ../../datasets/threedcodebench-parity)
  export OPENAI_API_KEY=... OPENAI_BASE_URL=...
  harbor run -p datasets/threedcodebench-parity -a codex -m openai/gpt-5.4-mini --ak version=0.171.0 -n 4 --job-name parity-r1
  # repeat as parity-r2 to parity-r5, then:
  python src/threedcodebench/aggregate_metrics.py jobs/parity-r1 jobs/parity-r2 jobs/parity-r3 jobs/parity-r4 jobs/parity-r5 --expected-tasks 50
  ```
- **Retry proxy (runs 4–5):** both sides set `OPENAI_BASE_URL` to the retry proxy, `scripts/retry_proxy.py` in the parity artifacts. It is not needed against an endpoint without spurious 403s.
- **Metric definitions:**
  - **Executability:** 0/1 per task, averaged over the scored trials. Only trials with a valid final reward count, and a valid 0 does. Trials voided by an infrastructure failure (grading did not finish, a grader error, or a reward Harbor marks invalid) are listed by `aggregate_metrics.py` and kept out of every denominator. The script stops if a job has two scored trials for the same task.
  - **`cd_yawmin`:** the symmetric squared Chamfer distance between unit-sphere-normalised point clouds, minimised over 4 yaw rotations (lower is better). It is averaged over tasks whose GLB was produced.
  - **SigLIP-2 and Uni3D:** cosine similarities (higher is better), averaged as described in Notes & Caveats.

## Notes & Caveats

- **Patched reference script (`FanCoral_seed0`).** The published factory computes `n_ep` from a geometry-dependent candidate count but hardcodes five endpoint indices; when the count is not 5 (as in a clean Blender 5.0.0 run), `csr_matrix` receives index and data arrays of different lengths and raises `ValueError`. The adapter adds `n_ep = len(endpoints)` after the hardcoded indices, in both the oracle and the hidden reference. The other 211 reference scripts are used unmodified. This will be reported upstream.
- **Prompt variant.** Upstream ships near-identical prompts per CLI; the Claude Code variant names its tools ("Use the Write tool …"). The adapter uses the agent-neutral Codex-CLI wording for all agents; parity runs use the same wording on both sides.
- **Paths.** `$WORK_DIR` becomes `/workspace` and the hardcoded Blender path becomes `blender` on `PATH`. Upstream's `$WORK_DIR` is `tasks/results/text_to_3D_agent/<model>/<Instance>/` inside the repository, next to other tasks' outputs. Harbor's `/workspace` is empty, so agents explore less and cannot see other tasks (see the SigLIP-2 investigation under Parity).
- **Scoring timeouts raised from 240 s / 180 s to 600 s.** Upstream caps the render and GLB-export Blender calls at 240 s and 180 s, tuned for GPU rendering. On the CPU-only image several valid reference scripts exceed them (`BasketBase`, `PalmTree` render; `Bed` export) when trials run concurrently, so both caps are 600 s (the dataset card targets scripts that finish in under 5 minutes on one CPU core). The original side of the parity experiments must use the same caps. If the render call times out, the export call is skipped, since it would re-run the same script under the same cap.
- **`ElkhornCoral_seed0` reference is an empty mesh.** Its published factory script runs and leaves one mesh object (so it counts as executable), but in Blender 5.0.0 the surface-construction step leaves 0 faces (6 vertices, 4 edges before solidify/remesh), so the exported GLB has no geometry. Chamfer distance is therefore undefined for this task (`chamfer_status = BAD_REF_MESH`) on both sides and it drops out of the conditional mean; executability is unaffected. This will be reported upstream.
- **Some reference scripts are not bit-for-bit deterministic.** Neither upstream nor the verifier fixes `PYTHONHASHSEED`, and many reference scripts build a slightly different mesh in each Blender process.
  - Between two full oracle runs, Uni3D differs on 54 of 211 tasks and Chamfer on 38.
  - Baking `BedFrame`, `UShapedStaircase`, `Bush`, `PlantContainer` and `Snake` three times gives three different GLBs each; `Rug` gives the same file every time.
  - A few coral/plant factories (`TableCoral`, `DiffGrowthBaseCoral`, `LeatherCoral`, `Seaweed`) vary even with a fixed `PYTHONHASHSEED`.

  Upstream bakes the reference GLB once; the Harbor verifier re-bakes it in every trial (shipping baked GLBs would add ~2.7 GB to the dataset).

  Measured oracle self-distance: median ≈ 3e-4 per task. `TableCoral` has ranged from 0.012 to 0.103 across runs, which is comparable to the ≈ 0.07 agent average in the paper. Every other task stayed ≤ 0.014.

  The oracle's aggregates barely move. Per-task Chamfer and Uni3D for these instances are noisy, though, and so are run-level agent means: re-scoring the same 50 parity scripts moves a run's Uni3D by up to 0.003.
- **Chamfer sampling seed.** Upstream draws all per-instance sampling seeds from one RNG shared across a whole results directory; the Harbor verifier scores each task alone with a fresh RNG seeded 0. This only changes which surface points are sampled (oracle self-distance ≈ 1e-3 versus typical agent CD ≈ 0.07).
- **Penalized Chamfer.** Upstream's penalized mean uses 1.5 × the worst valid CD of the run, which is not a per-task quantity, so it is computed by `aggregate_metrics.py` at the job level rather than in the reward.
- **Which Chamfer is "CD" in Table 2.** Upstream reports both the plain CD (`cd`) and the minimum over 4 yaw rotations (`cd_yawmin`). Replaying the published GPT-5.4 mini runs (see Parity) gives a conditional `cd_yawmin` of 0.072, equal to Table 2's CD column, while plain `cd` is 0.093, so `cd_yawmin` is the Table 2 metric. Both are recorded.
- **SigLIP-2 and Uni3D run on CPU.** Upstream runs both on GPU. The grader calls the upstream functions with `device="cpu"`, float32 (also upstream's Uni3D precision), the pinned weights, and 4 torch threads (`NEURAL_THREADS`, so results do not depend on the host's core count). The SigLIP-2 text is the instance's upstream `prompt_description.txt` (copied to `tests/reference/<Instance>.txt`), which is what upstream's `prompt.txt` holds for text-to-3D. Uni3D's farthest-point sampling picks a random start point and upstream does not seed it; the grader seeds torch with 0 so repeated scoring gives the same value. As with Chamfer, each task's point sampling uses a fresh RNG seeded 0 (upstream uses one RNG across a whole results directory). `siglip2_text_image` is the mean over the 4 renders (`siglip2_text_image_max` and per-view values are also recorded). `aggregate_metrics.py` reports conditional means (SigLIP-2 over tasks with all 4 renders; Uni3D over tasks with both GLBs) and penalized means (failures count as 0). The parity scripts were re-scored by both scorers (about 300 scripts). SigLIP-2 matches (mean difference below 1e-4). The Harbor verifier's Uni3D averages about 0.002 lower than upstream's; individual scripts differ by up to 0.13 because the two point-sample differently.
- **Per-task files in `tests/` live only at instance-named paths.** `tests/` is the Docker build context of the grading image. Docker's incremental context transfer can keep a file from an earlier build when its path, size and modification time all match. Files written in the same kernel clock tick share an mtime, so in one oracle run two tasks whose `test.sh` differed only in a same-length instance name (`Pillar_seed0` / `Pillow_seed0`, `TriangleShelf_seed0` / `TruncatedTree_seed0`) were graded with the neighbouring task's `test.sh`. Since then `test.sh` and every other shared path are identical across tasks. The instance comes from `[verifier] env` and the caption sits at `reference/<Instance>.txt`. `evaluate.py` also refuses to score (no reward) if the reference files for the instance are missing.
- **Not adapted:** the image-to-3D track (upstream also publishes image-to-3D coding-agent runs, with the four reference views under `3DCodeBench_ModelLogs/inputs/`, but the paper's coding-agent results, Table 2, are text-to-3D only); the single-shot and multi-turn LLM tracks; DINOv3 image-image similarity (a reference-view metric that is not in Table 2); and the LLM judge.
- **The upstream `.agent_done` sentinel** is kept in the prompt and recorded in `metrics.json` but, as upstream, does not affect the score.
- **The agent's script runs isolated inside the grader.** Scoring has to execute the agent's script, so the verifier limits what that script can reach:
  - The grading container has no network (`network_mode = "no-network"` under `[verifier.environment]` in `task.toml`). The reference scripts are public, so with a network the script could download its own answer while it is graded. Everything grading needs is baked into the image. Harbor enforces the setting; it was checked with Harbor 0.27.0 on local Docker, where neither DNS nor transfers to hard-coded IP addresses get through.
  - It reads the submitted `/workspace/<Instance>.py` only if it is a regular file. A symlink is not followed and counts as not executable.
  - It bakes the hidden reference first, and from then on `tests/reference/` and the baked reference GLB are readable by root only.
  - It runs the script (render, then GLB export) as the unprivileged account `grader`, in a scratch directory under `/tmp`. The script cannot read the reference or write `/logs/verifier`.
  - It kills any processes the script leaves behind, then copies only regular files from the script's output directory (no symlinks) into `/logs/verifier/eval/generated/`.
  - As root it writes nothing inside that directory, and reads the helpers' JSON logs there without following symlinks. Blender's console output and the records written when a helper times out or leaves no log go to the root-owned `/logs/verifier/eval/generated/logs/` instead. Otherwise a symlink planted by the script during the render could make root overwrite the baked reference when the export starts. That was found in review and reproduced with the previous grader: the task's Chamfer and Uni3D then dropped out of the conditional means. With the current grader, the planted symlink has no effect.

  The network was closed after a later review. Until then, a script that downloads its reference from Hugging Face while it is graded scored at the oracle's level on `armchair-seed0` (Chamfer 0.0009, Uni3D 0.989). It now scores like a plain cube (0.089, 0.072). The parity runs were graded before the network was closed, but none of the 500 parity scripts accesses the network.

  Before the reference was isolated, a script could `exec` `/tests/reference/<Instance>.py` and score at the oracle's level on Chamfer and Uni3D (found in review; executability, the reward, was unaffected). Now that script also scores like a plain cube.

  A script that tries to write `reward.txt`, read the reference, and leave a process behind to rewrite the reward and swap its exported GLB for a symlink to the baked reference gets `PermissionError` on each attempt and scores like the plain cube.

  None of the 500 parity scripts on either side refers to the reference or its paths. The 300 scripts of runs 1–3, which ran under the previous grader, were re-scored with the current one:
  - executability is unchanged for all of them;
  - SigLIP-2 changes only on scripts whose own GLB differs between executions (agent scripts with unseeded randomness);
  - Chamfer and Uni3D also vary with the re-baked reference (see the next note).

  One limitation remains, as upstream: the script runs in the same Blender process as upstream `render.py`, which writes the render log, so a deliberately adversarial script could still fake its own render log. Trajectories and the archived script (`artifacts/workspace/<Instance>.py`) allow such cases to be audited. If privileges cannot be dropped (the verifier is not root, or the `grader` account is missing), nothing is scored: the trial gets no reward and shows up as failed.
- **The agent has network access while it works.** This matches upstream, which runs the CLIs unsandboxed, and the agent CLIs need it to reach their model API. The prompt does not mention the network. Since the reference scripts are public on Hugging Face, an agent could look one up during its run, on either side of the parity experiment; the isolation above only covers grading. No tool call in the 250 Harbor parity trajectories downloads anything (checked by searching for `curl`, `wget`, `pip install`, `git clone`, Python HTTP modules and URLs).
- **The reward is near-saturated.** The reward is executability, which is 0.986–1.000 for the coding agents in Table 2 and 1 in 499 of the 500 parity trials, so Harbor's job mean cannot rank agents. The Table 2 similarity metrics are in each trial's `metrics.json`, and `aggregate_metrics.py` turns them into the paper's numbers. They are not written to `reward.json`, because their Table 2 aggregates are not per-trial values: conditional means average only over trials that have a value, and the penalized Chamfer uses 1.5 × the job's worst valid CD.
- **Resource use.** The agent image is about 1.8 GB; the grading image about 9.7 GB (6.6 GB of it model weights), built once and shared by all tasks through Docker layer caching. Verification re-runs the agent's script up to twice plus the reference once, then loads the two models one after the other (peak memory about 6.3 GB, so the grader requests 16 GB). With 4 threads the model step takes about 10 s (SigLIP-2) plus about 30 s (Uni3D) per task. The whole verifier takes about 1 minute per task (median, 8 concurrent trials).

## Installation / Prerequisites

- Docker (Linux containers) and Harbor (`uv tool install harbor`).
- Python ≥ 3.12 and `uv` for the adapter package:
  ```bash
  cd src/threedcodebench
  uv sync
  ```
- Network access to huggingface.co (dataset and, at image build, the SigLIP-2 / Uni3D weights), github.com (upstream helpers, Uni3D encoder) and download.blender.org (image build). The grading container itself runs without network access.
- About 12 GB of free disk for the two images.
- API keys for the agent/model you evaluate (e.g. `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`).

## Troubleshooting

- **Image build is slow or times out:** the Blender 5.0.0 archive is ~390 MB and the grading image also downloads ~6.6 GB of weights; build once with Docker layer caching (all tasks share the same layers, only the final `COPY` of `tests/` differs) or raise `--environment-build-timeout-multiplier`.
- **Model step fails (`neural_metrics.py`):** see `verifier/eval/neural_metrics.log`; the trial records a grader error and no reward. Out-of-memory is the usual cause when the runtime enforces a smaller memory limit than the 16 GB requested.
- **`ERR_TIMEOUT` on heavy scripts under high concurrency:** Cycles uses every visible core; reduce `-n` when running many trials on one host.
- **Inspecting a failure:** `verifier/metrics.json` has the stage statuses and tracebacks; `verifier/eval/generated/` holds the copied script, renders and GLB, and `verifier/eval/generated/logs/` the Blender console output of the agent's script.

## Citation

```bibtex
@article{gao2026threedcodebench,
  title={3DCodeBench: Benchmarking Agentic Procedural 3D Modeling Via Code},
  author={Gao, Yipeng and Shu, Lei and Ye, Genzhi and Xiong, Xi and Makadia, Ameesh and Guo, Meiqi and Itti, Laurent and Chen, Jindong},
  journal={arXiv preprint arXiv:2606.01057},
  year={2026},
  url={https://arxiv.org/abs/2606.01057}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Zhenbang Du](mailto:zdu89@gatech.edu) ([@ZhenbangDu](https://github.com/ZhenbangDu)).

**Issues and Contributions:**
- Submit issues and pull requests to [harbor-framework/adapters](https://github.com/harbor-framework/adapters).

## Acknowledgement

> API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).
