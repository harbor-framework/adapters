# BrowseComp-Plus → Harbor Adapter

## Overview

Converts [BrowseComp-Plus](https://texttron.github.io/BrowseComp-Plus/), a fixed-corpus deep-research benchmark, into Harbor tasks. The upstream `test` split has **830 queries**. Task generation decrypts upstream records locally; generated data is not included in this adapter repository.

Current migration PR: [adapters#61](https://github.com/harbor-framework/adapters/pull/61).

This contribution migrates [harbor#1511](https://github.com/harbor-framework/harbor/pull/1511), source head `eedc646d0637ebbefe459a5bd965fa242faecac6`, into the standalone adapters repository. [Migration review context](migration/REVIEW_CONTEXT.md) preserves review links, public validation artifacts, and outstanding decisions.

## What is BrowseComp-Plus?

[BrowseComp-Plus](https://github.com/texttron/BrowseComp-Plus) evaluates multi-step retrieval and answer synthesis over a controlled document collection. The primary workflow uses BM25, `search`, and `get_document`. Accuracy is evaluated against the benchmark's reference answer.

This is distinct from the 1,266-task open-web **BrowseComp** adapter in [harbor#2355](https://github.com/harbor-framework/harbor/pull/2355), migrated to [adapters#44](https://github.com/harbor-framework/adapters/pull/44). Those PRs are cross-referenced for coordination; their tasks, protocols, and scores are not combined here.

## Adapter Features

- Independent uv package and canonical `browsecomp-plus` generation command; `browsecomp_plus` remains a compatibility alias.
- Full split, explicit query IDs, deterministic sampling, and the 30 archived parity query IDs.
- Packaged `browsecomp_plus.deep_research_agent:DeepResearchAgent` custom Harbor agent, version `1.0.11`, with its installation template available after wheel installation.
- Task-local BM25 tools, oracle answer wiring, and a **separate verifier container** using the existing exact-match / LLM-judge scoring.
- Runtime pinned to **Harbor 0.31.0**. The agent uses the local corpus during evaluation and the separate verifier receives the judge credentials.
- `origin_agents/` retains the original-style search agent reference. The upstream parity fork is the canonical location for the original-side scorer.

The custom agent wraps the original search/retrieve/answer workflow. Historical metadata calls the original side `search-agent@1.0.0` and the Harbor side `deep-research-agent@1.0.11`; equivalent behavior remains a methodology claim to check, including turn limits and tool/prompt alignment. Supplementary Claude Code runs are separate from this comparison.

## Generated Task Structure

```text
datasets/browsecomp-plus/
├── indices/bm25/                # shared retrieval assets, not one copy per task
└── <query-id>/
    ├── task.toml               # name: texttron/browsecomp-plus-<query-id>
    ├── instruction.md
    ├── environment/
    │   ├── Dockerfile
    │   ├── docker-compose.yaml
    │   ├── tools_wrapper.py
    │   └── skills/searchers/
    ├── solution/
    │   ├── solve.sh
    │   └── oracle_config.json
    └── tests/
        ├── Dockerfile           # independent grading image; bundles these tests
        ├── docker-compose.yaml  # bridge egress; no per-trial subnet needed
        ├── config.json
        ├── test.sh
        └── test_outputs.py
```

The task declares `/app/prediction.txt` as an artifact. Harbor collects it after the agent runs and restores it at the same path inside the separate verifier. `tests/Dockerfile` bundles the grader and `config.json`; neither is copied into the agent image. The runtime probe checks that grading files, reference answers and judge credentials are absent from the agent before submission.

The Docker Compose file mounts the shared `../../indices` directory read-only at `/app/indices`. Prepare the BM25 files on the Docker host before running a model. Harbor allows setup network access for dependencies and denies egress during evaluation by default. For an API-backed agent, allow only its inference endpoint with `--allow-agent-host <hostname>` or the job config's `agents[].extra_allowed_hosts`. The parity config lists `api.openai.com`. For a different solver base URL, replace the host in that list. Docker must support Harbor's network sidecar. When `/proc/config.gz` is available in the Docker VM, Harbor checks for `CONFIG_NFT_FIB_INET=y` or `=m`. Trial setup fails if the environment cannot enforce its phase policy. Deployments outside local Docker need to provision the same index and an equivalent network policy.

## Run Evaluation / Harness

Registry execution is only available after the team confirms publication. Historical [dataset PR #180](https://github.com/harbor-framework/harbor-datasets/pull/180) was merged, but current registration and encrypted-data handling remain under discussion in [harbor-datasets#246](https://github.com/harbor-framework/harbor-datasets/issues/246). No working registry ID is claimed here. After publication, the intended command is `harbor run -d texttron/browsecomp-plus -a oracle`.

For local development, run from this adapter directory:

```bash
cd src/browsecomp-plus
uv sync --extra agent
uv run browsecomp-plus --output-dir datasets/browsecomp-plus --task-ids 1

# Default config runs oracle. Docker must be running.
uv run --extra agent harbor run -c run_browsecomp_plus.yaml

# Single-task oracle smoke (use an ID that was generated).
uv run --extra agent harbor trial start -p datasets/browsecomp-plus/1 -a oracle

# Custom agent import is explicit; it is not registered as a Harbor built-in.
uv run --extra agent harbor run -p datasets/browsecomp-plus \
  --agent-import-path browsecomp_plus.deep_research_agent:DeepResearchAgent \
  --allow-agent-host api.openai.com -m gpt-6.1-terra
```

Model runs can incur API costs. Agree any new parity plan with the maintainers before execution. `run_parity.yaml` is a proposed, single-run reproduction config, not evidence of a new experiment.

## Usage: Create Task Directories

```bash
cd src/browsecomp-plus
uv sync
uv run browsecomp-plus --output-dir datasets/browsecomp-plus
uv run browsecomp-plus --output-dir datasets/debug --task-ids 1 6 7 --overwrite
uv run browsecomp-plus --output-dir datasets/parity --split parity

# Reuse an existing directory containing bm25/.
uv run browsecomp-plus --output-dir datasets/debug --limit 1 \
  --indices-dir /absolute/path/to/indices

# Generate without downloading indices; retrieval will need assets before use.
uv run browsecomp-plus --output-dir datasets/debug --limit 1 --skip-download
```

The default output is `datasets/browsecomp-plus` under the current directory. The dataset itself still needs Hugging Face access or an existing local HF cache, including with `--skip-download`. Generation loads a pinned dataset revision and downloads only the pinned BM25 snapshot by default. `--indices-dir` accepts an explicitly supplied local index. `--split parity` selects the 30 archived query IDs before other filters. The source revisions and IDs are recorded in [sources.py](src/browsecomp_plus/sources.py).

## Comparison with Original Benchmark (Parity)

The table reports the **historical comparison**. Scores are percentages, with sample SEM across the five run scores. The reporting strings use the retained rounded per-run values.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| search-agent@1.0.0 / deep-research-agent@1.0.11 | gpt-5-mini | Accuracy | 5 per side | 30 of 830 scheduled (3.61%) | 17.424 ± 1.579 | 20.000 ± 1.489 |

Original correct/completed counts were **4/29, 6/30, 5/25, 6/30, 4/30**. Harbor counts were **5/30, 5/30, 7/30, 6/30, 7/30**. As a sensitivity check, counting each missing Original result as zero and using 30 scheduled queries per run gives **16.667 ± 1.491** percentage points for Original and **20.000 ± 1.491** for Harbor. These figures use the exact integer counts. The reason for the missing outputs and the match status still require confirmation.

Public evidence:

- [Original adapter PR and review history](https://github.com/harbor-framework/harbor/pull/1511).
- [Original-side parity fork](https://github.com/wizard1203/BrowseComp-Plus-parity).
- [Historical merged dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/180).
- [HF parity discussion #246](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/246), with both sides, result collections, configs, and oracle material.
- [Evidence inventory and immutable artifact references](migration/REVIEW_CONTEXT.md).

### Reproduction preparation

Generate the archived subset with `--split parity` into a fresh `datasets/parity` directory. The five Harbor jobs and the three complete original runs record the same 30 IDs. The first 30 rows of the pinned dataset contain a different set of IDs. After a matching plan is agreed, run `uv run --extra agent harbor run -c run_parity.yaml` from this directory. The config uses BM25, `k=5`, snippets of 512 tokens, and the recorded Harbor limits of 30 turns / 10,000 output tokens.

Use the pinned original-side fork for the original search client and the offline scorer at `scripts_evaluation/evaluate_with_openai.py`. Generated Harbor trials use `tests/test_outputs.py` through `tests/test.sh`. The public summaries identify the runs and counts. Exact executed scorer revisions are unrecorded.

```bash
git clone https://github.com/wizard1203/BrowseComp-Plus-parity.git
cd BrowseComp-Plus-parity
# Snapshot inspected during migration; not asserted to be the old run revision.
git checkout 56534c8453a9efe37862f0173cf221974a99a49c
uv sync
mkdir -p data topics-qrels
uv run python scripts_build_index/decrypt_dataset.py \
  --output data/browsecomp_plus_decrypted.jsonl \
  --generate-tsv topics-qrels/queries.tsv
# IDs recorded across the five archived Harbor jobs. Preserve the query TSV order.
parity_ids='1 3 5 6 7 8 10 11 12 15 18 20 22 23 25 26 27 30 33 36 37 39 41 46 49 50 51 52 53 54'
awk -F '\t' -v ids="$parity_ids" 'BEGIN {n=split(ids,a," "); for(i=1;i<=n;i++) keep[a[i]]=1} $1 in keep' \
  topics-qrels/queries.tsv > topics-qrels/queries-parity.tsv
test "$(wc -l < topics-qrels/queries-parity.tsv)" -eq 30
```

Prepare BM25 under `indexes/bm25` using this adapter's `scripts_build_index/download_indexes.sh` from its uv environment or the Hugging Face Python API. The original runner needs Java, Pyserini and the upstream dependencies. The commands below document the historical model alias and illustrate the runner and scorer interfaces.

```bash
uv run python search_agent/openai_client.py \
  --query topics-qrels/queries-parity.tsv --model gpt-5-mini \
  --searcher-type bm25 --index-path ./indexes/bm25 \
  --output-dir runs/bm25/gpt-5-mini --k 5 \
  --snippet-max-tokens 512 --max-iterations 50 \
  --get-document --query-template QUERY_TEMPLATE

uv run python scripts_evaluation/evaluate_with_openai.py \
  --input_dir runs/bm25/gpt-5-mini \
  --ground_truth data/browsecomp_plus_decrypted.jsonl \
  --eval_dir evals/gpt-5-mini \
  --qrel_evidence topics-qrels/qrel_evidence.txt --model gpt-5-mini
```

The pinned fork illustrates the documented settings. These are the differences to align in any new matched run.

| Setting | Original fork | Harbor reference config |
|---|---|---|
| Model request | Responses API, `max_output_tokens=10000` | Chat Completions, remaining output budget in `max_completion_tokens` for GPT-5 and GPT-6 |
| Tools and turns | BM25 `k=5`, `get_document` opt-in and observed in archived metrics, 50 iterations in the documented command | BM25 initial `k=5`, search and `get_document` with optional `k`, 30 turns in the archived configs |
| Prompt and prediction | Query passed to the upstream query template, full final message available to the scorer | Task instruction wrapped in the agent template, extracted final answer written to `prediction.txt` |

The runnable configs use `gpt-6.1-terra` because OpenAI retired `gpt-5-mini`. The historical comparison retains its original model name. Use the same 30 query IDs, model snapshot, judge, prompt, tools, and budgets on both sides of an agreed comparison. Track completion and infrastructure errors alongside scheduled-query accuracy. [OpenAI API deprecations](https://developers.openai.com/api/docs/deprecations)

### Separate historical evidence

- **Oracle:** 830/830, mean reward 1.0, zero errors in the published oracle rerun. This checks task/solution/verifier wiring and does not establish model parity.
- **Supplementary Claude Code + gpt-5-mini:** one Harbor-only run, 27.6% on 29 completed tasks.
- **Supplementary Claude Code + Haiku:** historical mean 25.6% ± 2.2% SEM over three reported runs (30.00, 23.33, 23.33). The first completed 24 trials with six infrastructure errors; subsequent runs were resumed. They are not clean matched parity evidence.
- **Earlier Daytona high scores:** excluded because absent indices caused retrieval failure and subsequent answer leakage through local-file inspection. These must not be used as benchmark scores.

## Notes & Caveats

### Migration and acceptance

The migration carries the benchmark task prompts and reference answers forward. The review follow-up updates provider request parameters, separates grading errors from wrong answers, and configures agent egress policy. See [review continuity and Harbor 0.31.0 controls](migration/REVIEW_CONTEXT.md#harbor-0310-single-task-verification) and [original migration validation](migration/VALIDATION.md).

The original 2026-10-28 migration used offline checks, without Docker or model runs. The 2026-12-06 follow-up adds separate verification and a real-task control harness, described below. Historical matched-parity methodology and dataset publication remain separate maintainer decisions; this change does not launch a model-solver parity rerun or republish datasets.

The guide's Harbor source compatibility reference is `99218a4611e3bd76e49ce3b5f977e8c8134ad3ac`. The standalone package's optional agent dependency and local check versions are recorded separately in `pyproject.toml` and the validation report; neither establishes which Harbor revision produced the historical runs.

### Historical separate-verifier controls (2026-12-06)

Task `texttron/browsecomp-plus-1` scored **1.0** with the reference solution and **0.0** with a fixed wrong answer graded by `deepseek-flash`. The wrong-answer control used one judge request with thinking disabled. See the [dated validation report](migration/SEPARATE_VERIFIER_VALIDATION_20261206.md).

Install with `uv sync --extra agent --group dev`, then run the harness on task 1.

```bash
# Export a working judge configuration separately from solver credentials.
export BROWSECOMP_JUDGE_API_KEY="..."
export BROWSECOMP_JUDGE_BASE_URL="https://api.deepseek.com"
export BROWSECOMP_JUDGE_MODEL="deepseek-flash"
uv run --extra agent python scripts/validate_separate_verifier.py --task-id 1
```

The harness runs the upstream reference solution first and then a fixed, deliberately wrong submission on the same real task. It uses the generated production agent environment, a separate grading image, and native Harbor artifact transfer. It requires rewards 1 and 0, valid parsed verdicts, no trial errors, and a real semantic judge response for the negative control. It checks grading files and judge credentials are absent before the agent submits. Neither control calls a model solver or exercises BM25 retrieval.

For a credential-free oracle control alone, use `--control oracle`. `--control wrong` requires a working judge key. Raw tasks, submitted answers, and private trial logs stay under the ignored `datasets/` output directory; the generated `summary.json` contains safe aggregate evidence only. Existing historical parity artifacts are unchanged.

### Inherited benchmark deviations

- Generation decrypts queries into instructions and keeps answers in verifier/oracle directories. Those directories must remain outside normal agent exposure; filesystem access restrictions in the instruction alone are not a security boundary.
- The verifier first normalizes answers for exact equality, including shortened year ranges. Non-exact answers require a configured judge and a valid verdict. Missing credentials, API failure and invalid verdicts are verifier errors. Missing or unusable submission files score zero.
- The separate verifier receives the prediction artifact. Retrieval and tool metrics are null when a usable trajectory is unavailable. Agent trajectories remain in the trial logs for offline analysis.
- The 30 archived queries cover 3.61% of the benchmark. They are a fixed reproduction subset.
- BM25 is the primary documented path. Dense FAISS/ReasonIR require additional upstream Tevatron/model/GPU dependencies; they have no fresh end-to-end validation here.
- The BM25 index is retrieved before evaluation. Deployments need enough storage and must make the index available locally in the agent environment.
- Generated data and full traces can contain benchmark plaintext. This PR carries source code and safe aggregate evidence only, while publication is coordinated in harbor-datasets#246.

## Installation / Prerequisites

Use Python **3.12+** and uv. Install generation dependencies with `uv sync`. Install `--extra agent` for the external Harbor CLI and the packaged custom agent. Development checks use `uv sync --group dev`.

Local evaluation requires Docker and the provided task image. Java 21 / Pyserini are installed in that image; the original-side runner needs them on its own host. BM25 generation does not require host CUDA, FAISS, or flash-attn. API credentials are required for model execution and semantic judging, independently of task generation.

Set `BROWSECOMP_JUDGE_API_KEY`, `BROWSECOMP_JUDGE_BASE_URL` (normally ending in `/v1`), and `BROWSECOMP_JUDGE_MODEL` for the judge. The task/config maps these to `OPENAI_API_KEY`, `OPENAI_BASE_URL`, and `JUDGE_MODEL` only in the verifier. Solver credentials remain separate under `agent.env`; `run_parity.yaml` shows that mapping explicitly. The agent extra pins Harbor 0.31.0 and the job configs use its `n_samples` field. For Claude Code experiments, configure its own Anthropic credentials and restrict its tools to the benchmark protocol; historical `ANTHROPIC_BASE_URL` must omit `/v1`.

## Troubleshooting

| Issue | Action |
|-------|--------|
| `huggingface-cli` missing | Generation now uses the declared `huggingface_hub` Python dependency; no legacy CLI is required. |
| Historical run download unavailable | Historical runs are optional and no longer part of task generation. Use preserved artifact links for evidence. |
| Custom agent import fails | Install `uv sync --extra agent` and use `browsecomp_plus.deep_research_agent:DeepResearchAgent`. |
| Empty searcher/index/number environment values | Runtime helpers and compose defaults now handle empty settings consistently. |
| Corpus unavailable | Keep `indices/bm25` next to tasks, or supply `--indices-dir`; check mount/network/storage before model runs. |
| Missing model judge key | Exact matches still work; export `BROWSECOMP_JUDGE_API_KEY` before semantic checks. Missing judge credentials cause a verifier error for non-exact submissions. |
| Nonzero generator exit | Inspect the load/filter/generation error; incomplete generation no longer silently exits successfully. |
| Docker connection fails | Start Docker before evaluation; offline unit tests and generation checks do not need it. |

## Citation

```bibtex
@article{chen2025BrowseCompPlus,
  title={BrowseComp-Plus: A More Fair and Transparent Evaluation Benchmark of Deep-Research Agent},
  author={Chen, Zijian and Ma, Xueguang and Zhuang, Shengyao and Nie, Ping and Zou, Kai and Liu, Andrew and Green, Joshua and Patel, Kshama and Meng, Ruoxi and Su, Mingyi and Sharifymoghaddam, Sahel and Li, Yanxi and Hong, Haoran and Shi, Xinyu and Liu, Xuye and Thakur, Nandan and Zhang, Crystina and Gao, Luyu and Chen, Wenhu and Lin, Jimmy},
  year={2025},
  journal={arXiv preprint arXiv:2508.06600}
}
```

## Authors & Contributions

Developed and maintained by [Zhenheng Tang](mailto:coolzhtang@gmail.com). The original contribution and review history remain at [harbor#1511](https://github.com/harbor-framework/harbor/pull/1511). Original BrowseComp-Plus: Zijian Chen, Xueguang Ma, and the benchmark authors credited in each task's `[task].authors`.

Submit adapter issues and changes to [harbor-framework/adapters](https://github.com/harbor-framework/adapters). This migration preserves attribution and existing evidence; related BrowseComp work is independently credited in adapters#44.

## Acknowledgement

Historical parity inference compute was generously supported by [2077AI](https://www.2077ai.com/).
