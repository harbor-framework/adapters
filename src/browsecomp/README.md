# BrowseComp → Harbor Adapter

## Overview

This adapter converts all 1,266 records in OpenAI's BrowseComp test set into Harbor tasks. It intentionally provides two different execution lanes:

1. **`simple-evals-one-shot`** runs the selected candidate model once, without tools or an agent loop, following OpenAI's public [`simple-evals`](https://github.com/openai/simple-evals/tree/652c89d0ca9df547706735883097e9537d40dc47) execution protocol as closely as the selected model permits.
2. **`agentic-search`** keeps the official dataset and grader, while using a Harbor agent harness such as Codex or Terminus 2, a sandbox provider such as Daytona, web tools, and retained trajectories.

The checked-in examples evaluate the same candidate, GPT-5.6, in both lanes. The one-shot score measures a model-only Chat Completions call. The agentic score measures the complete model + harness + tools + budget system and must be reported that way. Their difference is the joint effect of the harness, search, and additional test-time compute, not a pure model comparison.

At run time the trusted runner downloads OpenAI's encrypted CSV from:

`https://openaipublic.blob.core.windows.net/simple-evals/browse_comp_test_set.csv`

It pins SHA-256 `7b24471cd5b3eb2a46830a14802b5c029ea62f488ff75a0f88af7923d1454abf` and rejects a different payload. OpenAI's 295-record BrowseComp Long Context dataset is a separate benchmark and is not used here. The ported `simple-evals` code is MIT-licensed; its notice ships with the adapter package.

Publish only the scaffolds produced by `browsecomp`. Keep trial logs, trajectories, screenshots, and runner scratch files containing real samples private.

## What is BrowseComp?

BrowseComp contains 1,266 hard-to-find factual questions with short, objectively gradable answers. The paper targets persistent browsing systems, but the public `simple-evals` repository does **not** contain the paper's Deep Research agent loop. Its BrowseComp path makes one candidate-model call per task and one grader-model call.

## Adapter Features

The shared task layer preserves the official:

- encrypted dataset URL, row order, XOR/SHA-256 decryption, and task count;
- `Explanation` / `Exact Answer` / `Confidence` query template;
- full grader prompt and binary accuracy metric;
- `gpt-4.1-2025-04-14` grader, helpful-assistant system message, temperature `0.5`, and 2,048 max tokens;
- `random.Random(0).sample(...)` semantics through `--examples N`.

The registry stores a row selector and checksum. The runner prepares a private `instruction.md` containing exactly the formatted official query, including its original final byte. The candidate receives the current question. The runner places that row’s ground truth in the private verifier build context (`tests/ground_truth.json`). Harbor builds the separate verifier from it at grading time, after stopping the agent environment.

### One-shot lane protocol

[`reference_agent.py`](src/browsecomp/reference_agent.py) performs one logical candidate completion with no browser, tools, history, MCP server, or model loop:

```text
API: chat.completions
model: gpt-5.6 (the checked-in default; resolves to gpt-5.6-sol)
system: You are a helpful assistant.
user: <exact formatted QUERY_TEMPLATE>
temperature: 0.5
reasoning_effort: none
max_completion_tokens: 2048
```

The pinned `simple-evals` revision predates GPT-5.6 and only defines a GPT-4.1 profile. GPT-5.6 rejects the deprecated `max_tokens` field, so this lane uses [`max_completion_tokens`](https://platform.openai.com/docs/api-reference/chat/create) and disables reasoning, retaining the original temperature of `0.5` and the full 2,048-token completion budget. The prompt, one-call structure, absence of tools, and retry behavior are unchanged: a `simple-evals`-compatible GPT-5.6 run, not an official OpenAI profile.

Only `gpt-3.5*` and `gpt-4*` candidates keep upstream's `max_tokens` request; every later model gets the shape above, so a new model family needs no adapter change. Some models cannot honor it: probed on 2026-11-30, `gpt-6-sol`, `gpt-6-luna`, and `gpt-6.1-terra` accept it unchanged, while `gpt-6-astra`, `gpt-6.1-sol`, `gpt-6.2-sol`, and `gpt-6.2-astra` refuse `reasoning_effort=none` and, once reasoning is on, any temperature other than the default. For such a model the agent resends with `reasoning_effort=low` and without `temperature`, logs a warning, and records the change: the trial's `protocol` gains the suffix `+relaxed-sampling` and `sampling_adjustments` lists the requested and sent values. A relaxed run is not the upstream protocol and is not comparable with the parity results; reasoning tokens also count against the 2,048-token budget.

Changing the candidate to `openai/gpt-4.1-2025-04-14` automatically restores the exact public-runner request fields (`temperature=0.5`, `max_tokens=2048`). That historical profile is useful for protocol conformance, but it is not required for normal GPT-5.6 evaluation.

The returned `message.content` is copied byte-for-byte to `/app/response.txt`; it is not stripped, reformatted, or given an extra newline. `None` content and generic API failures use OpenAI's unbounded exponential transport retry loop. A `BadRequestError` returns the exact upstream sentinel `No response (bad request).`, except when the API reports an unsupported parameter or value that has no substitute above: that is a configuration error, so the agent raises and the trial records an exception instead of a score. Harbor's agent and verifier timeouts are the outer operational bounds.

The grader follows the same sampler behavior. A missing Harbor artifact scores zero without an API call; an existing empty or whitespace-only artifact is still sent to the grader, matching the public evaluator's treatment of model output.

In this lane a missing artifact means the run failed before a response was uploaded, never that the model answered wrongly. If the candidate call outlives the agent timeout, Harbor records `AgentTimeoutError` in the trial's `exception_info` and still runs the verifier, which writes reward `0` with reason `missing response`. Count such trials as infrastructure failures: exclude them from accuracy and rerun them. Other agent exceptions, such as a missing `OPENAI_API_KEY`, stop the trial before verification. The reported one-shot runs had no trial exceptions.

### Agentic lane protocol

Use [`run_browsecomp_search_pilot.yaml`](run_browsecomp_search_pilot.yaml) for the [matched search pilot](#search-enabled-codex-pilot). It runs Codex 0.154.0 in Docker with `openai/gpt-5.6-sol`, `xhigh` reasoning and live web search on the same 30 seed-0 tasks as the one-shot study.

[`run_browsecomp_agentic.yaml`](run_browsecomp_agentic.yaml) retains the historical Daytona setup with the `openai/gpt-5.6` alias, `max` reasoning and an unpinned Codex version. The exploratory 24/30 run predates the current answer-source instruction.

`browsecomp run` automatically adds [`agentic_instruction.md`](src/browsecomp/agentic_instruction.md) to agentic jobs unless their extra instructions already specify `/app/response.txt`. The file tells the agent where to save its answer and warns against answer-key lookups. The launcher leaves oracle and one-shot jobs unchanged. Run the one-shot reference and browsing agents in separate jobs because Harbor shares extra instructions across all agents in a job.

This configuration is a Harbor-native system evaluation, not a reconstruction of OpenAI's private BrowseComp or GPT-5.6 harness. Replacing Codex with Terminus 2 or another agent is supported, but changes the measured system and therefore the score's meaning.

Its public networking does not block benchmark answer sources; the appended instruction forbids using them and `browsecomp-audit` checks finished runs. See [Benchmark integrity and answer-copying](#benchmark-integrity-and-answer-copying).

## Generated Task Structure

```text
browsecomp-0001/
├── task.toml
├── instruction.md
├── environment/
│   └── Dockerfile
├── solution/
│   └── solve.sh
└── tests/
    ├── Dockerfile
    ├── grader.py
    ├── official_protocol.json
    └── test.sh
```

`/app/response.txt` is the only configured grading artifact. The verifier runs separately, so the answer, judge code, and judge credential are not available in the agent container.

The public `instruction.md` is a launcher notice. The published solver and both published Docker build contexts contain no answer; a plain `harbor run` on a scaffold stops on the unset `BROWSECOMP_USE_LAUNCHER` guard instead of scoring the notice. For an oracle job the runner also prepares the current reference answer inside the private `solution/` directory that Harbor delivers to the oracle.

The adapter code directory follows the standard Harbor package layout:

```text
src/browsecomp/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── uv.lock
├── run_browsecomp.yaml
├── run_browsecomp_agentic.yaml
├── run_browsecomp_oneshot.yaml
├── run_browsecomp_parity.yaml
├── run_browsecomp_parity_gpt56.yaml
├── run_browsecomp_search_pilot.yaml
├── parity_original_gpt56.py
├── simple-evals-grader.patch
├── search_reference.py
├── search_pilot/
│   ├── Dockerfile
│   └── compose.yaml
├── tests/
└── src/browsecomp/
    ├── __init__.py
    ├── adapter.py                       # Dataset download/decrypt and task generation
    ├── agentic_instruction.md           # Response file and answer-source instructions
    ├── audit.py                         # `browsecomp-audit` CLI: scan run logs for answer-source indicators
    ├── main.py                          # `browsecomp` CLI entry point
    ├── official.py                      # Pinned upstream protocol: templates, decryption, grader parsing
    ├── reference_agent.py               # One-shot Chat Completions reference agent (`import_path`)
    ├── runtime.py                       # Private task staging and Harbor launcher
    ├── OPENAI_SIMPLE_EVALS_LICENSE.txt  # Upstream MIT license for code ported in official.py
    └── task-template/
```

## Run Evaluation / Harness

### Running with Datasets Registry

The approved public tasks contain the row number, official checksum, and generic setup and grading files. [Dataset PR #340](https://github.com/harbor-framework/harbor-datasets/pull/340) submits all 1,266 scaffolds and includes a one-task launcher example. Registry publication is pending. Once registered, replace the local `datasets` block in a Harbor job such as [the oracle smoke config](run_browsecomp.yaml) with the registry source:

```yaml
datasets:
  - name: openai/browsecomp
    n_tasks: 1
```

Pass that job to `browsecomp run -c <job.yaml>`. Harbor resolves the registry or local source and applies its normal task filters. The launcher verifies the official CSV and row count once and prepares the selected questions in a private temporary directory before Harbor reads the instructions. The launcher removes this directory when Harbor exits. For a retry, use the same config and public scaffolds. Keep Harbor’s separate job logs private.

For registration, export the full set to a fresh directory under `harbor-datasets/datasets/browsecomp`, then use the repository’s [dataset manifest procedure](../../docs/adapters.mdx#step-8-register-the-dataset) to register the exported tasks as `openai/browsecomp`. See the [maintainer decision](https://github.com/harbor-framework/adapters/pull/44#issuecomment-6939033383).

### Using Job Configurations

For agentic search, follow the [Docker setup and run commands](#search-enabled-codex-pilot) to build the shared Codex image and run the matched pilot.

For the examples below, generate the full or parity scaffolds with the commands in Usage. Use `--env-file` if credentials are stored in a local dotenv file.

```bash
# GPT-5.6 under the corrected simple-evals-compatible one-shot protocol
PYTHONPATH=src/browsecomp/src uv run --project src/browsecomp --group test browsecomp run --env-file .env \
  -c src/browsecomp/run_browsecomp_oneshot.yaml

# Historical Daytona example with the current instructions (seed-0 30-task subset)
uv run --project src/browsecomp --group daytona --locked browsecomp run --env-file .env -c src/browsecomp/run_browsecomp_agentic.yaml

# Verifier plumbing smoke test using the oracle (one task)
uv run --project src/browsecomp --group test browsecomp run --env-file .env -c src/browsecomp/run_browsecomp.yaml
```

[`run_browsecomp.yaml`](run_browsecomp.yaml) deliberately sets `n_tasks: 1` because every oracle trial still makes a paid grader call. Remove that line to verify all 1,266 tasks, as in the recorded full-scale oracle run.

Mind agentic-lane cost before scaling up: live web-search loops accumulate context, and the observed candidate cost on the seed-0 subset ranged $0.28–4.49 per task (mean ≈ $1.27; add a `task_names` filter to smoke-test a single task first). Every scored task normally makes a grader call; the one-shot lane also makes one candidate call. For agentic runs, preserve the job config, agent version, ATIF trajectory, and trial results.

To use a different Harbor harness, change the `agents` block. The resulting score applies to that harness.

### Running Individual Trial

To run a specific local task, replace the `datasets` block in your Harbor job with:

```yaml
tasks:
  - path: datasets/browsecomp/browsecomp-0001
```

Run it with `browsecomp run -c <job.yaml>`. Choose the sandbox under `environment` and the harness and model under `agents`. The verifier requires `OPENAI_API_KEY` for the pinned grader.

## Usage: Create Task Directories

Generate publication scaffolds offline from the repository root (the equivalent canonical entry point is `cd src/browsecomp && uv run browsecomp --output-dir ../../datasets/browsecomp`):

```bash
uv run --project src/browsecomp browsecomp --output-dir datasets/browsecomp
```

Available flags:

- `--output-dir` — directory to write generated tasks (default: `datasets/browsecomp`).
- `--limit N` — generate the first N rows for a smoke test.
- `--overwrite` — replace generated tasks after adapter changes.
- `--task-ids 1 browsecomp-0042` — generate selected 1-based rows.
- `--examples N` — reproduce OpenAI's seed-0 random subset selection.
- `--split parity` — generate the recorded seed-0 30-task subset, identical to `--examples 30`; cannot be combined with `--examples`, `--limit`, or `--task-ids`.
- `--dataset-path PATH` — validate an offline copy during export, or supply it to `browsecomp run` to avoid its download. Both paths enforce the official checksum.

Task IDs are stable, from `browsecomp-0001` through `browsecomp-1266`, and derive from the fixed CSV row order.

## Comparison with Original Benchmark (Parity)

Matched one-shot parity was run on the deterministic seed-0 `--examples 30` subset with a `gpt-5.6-sol` candidate and the pinned `gpt-4.1-2025-04-14` judge on both sides, three runs per side:

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | ---: | ---: | --- | --- |
| `browsecomp-simple-evals-one-shot@0.1.0+simple-evals.652c89d0ca9d` | `gpt-5.6-sol` | Accuracy | 3 | 30 (2.4%) | 0.067 ± 0.000 | 0.089 ± 0.011 |

Per-run scores are recorded in [`parity_experiment.json`](parity_experiment.json); the run ranges overlap only at their boundary (`0.0667` appears on both sides). The original side is the pinned public runner plus the one-line openai/simple-evals#67 grader fix, driven by [`parity_original_gpt56.py`](parity_original_gpt56.py); the Harbor side is [`run_browsecomp_parity_gpt56.yaml`](run_browsecomp_parity_gpt56.yaml). With only 2–3 successes per 30-task run, satisfying the range-overlap rule does not establish full-benchmark equivalence. The [maintainer accepted this comparison as the one-shot pilot](https://github.com/harbor-framework/adapters/pull/44#issuecomment-7373781108). A `gpt-4.1` candidate probe scored 0/30 and is not reported as parity. The [matched Codex search pilot](#search-enabled-codex-pilot) reports one paired run. The earlier Daytona run is documented under Notes & Caveats.

The historical GPT-4.1 profile remains the protocol-conformance anchor: it is the only candidate profile in the pinned public runner (see [`run_browsecomp_parity.yaml`](run_browsecomp_parity.yaml)); scoring still requires the correction below.

### Preparing the reported GPT-5.6 experiment

Run these setup commands from this repository's root. Use a fresh checkout/output location and keep `OPENAI_API_KEY` in the local `.env`. The locked test environment supplies the dependencies used by both runners. The original-side wrapper imports only the BrowseComp evaluator and Chat Completions sampler, so it does not need the unrelated `human-eval` checkout.

```bash
export BROWSECOMP_REPO="$PWD"
export UV_PROJECT_ENVIRONMENT="$BROWSECOMP_REPO/tmp/browsecomp-venv"
uv sync --project src/browsecomp --group test --locked
mkdir -p tmp/browsecomp-original
git clone https://github.com/openai/simple-evals.git tmp/browsecomp-original/simple-evals
git -C tmp/browsecomp-original/simple-evals checkout --detach 652c89d0ca9df547706735883097e9537d40dc47
git -C tmp/browsecomp-original/simple-evals apply --check "$BROWSECOMP_REPO/src/browsecomp/simple-evals-grader.patch"
git -C tmp/browsecomp-original/simple-evals apply "$BROWSECOMP_REPO/src/browsecomp/simple-evals-grader.patch"
uv run --project src/browsecomp --locked browsecomp \
  --output-dir datasets/browsecomp-parity --split parity
```

[`simple-evals-grader.patch`](simple-evals-grader.patch) contains only the `group(0)` → `group(1)` correction proposed in [openai/simple-evals#67](https://github.com/openai/simple-evals/pull/67). The wrapper checks the patched evaluator's SHA-256 before creating API clients or loading the dataset; an unpatched or different evaluator stops with an error. `original_parity_repo` points to this reproduction bundle, with the upstream commit pinned explicitly above.

### Reproducing the original benchmark side

After coordinating new runs and the required two-sided sanity checks with maintainers, execute one original-side run from the directory containing `simple-evals/`:

```bash
cd "$BROWSECOMP_REPO/tmp/browsecomp-original"
run=1
uv run --project "$BROWSECOMP_REPO/src/browsecomp" --group test --locked \
  --env-file "$BROWSECOMP_REPO/.env" \
  python "$BROWSECOMP_REPO/src/browsecomp/parity_original_gpt56.py" \
  > "original_gpt56_run${run}.log"
```

The wrapper fixes `gpt-5.6-sol`, the seed-0 30-task sample, temperature `0.5`, `max_completion_tokens=2048`, `reasoning_effort="none"`, and the `gpt-4.1-2025-04-14` judge. Preserve its stdout; it contains aggregate scores, not per-task judgments.

### Reproducing the Harbor side

Run the matching Harbor side next, from this repository's root:

```bash
cd "$BROWSECOMP_REPO"
PYTHONPATH=src/browsecomp/src uv run --project src/browsecomp --group test --locked \
  browsecomp run --env-file .env -c src/browsecomp/run_browsecomp_parity_gpt56.yaml
```

After both sides complete successfully, repeat the original/Harbor pair for runs 2 and 3, changing `run` for each original log. Harbor assigns each run a unique timestamped job directory. Retain configs, results, runtime revisions, and private trial artifacts. These commands reproduce the documented protocol and subset using the locked Harbor release, `0.27.0`; the historical Harbor revision and complete historical dependency environment were not recorded, so they are not an exact reconstruction of July's runtime.

Accuracy is the fraction of tasks whose reward is `1`; each task's reward is the official grader's binary `correct: yes/no` judgment.

### Search-enabled Codex pilot

On December 3, 2026, direct Codex scored **27/30 (90.0%)** and Harbor scored **26/30 (86.7%)** on the same seed-0 questions. Both got 26 right and missed the same three. The only difference was `browsecomp-0622`, which the reference answered correctly. Each side contributed one valid score per task. Run-level sample SEM is undefined for a single paired run. [Per-task scores, terminal screenshots and recovery records](https://huggingface.co/datasets/harborframework/parity-experiments/blob/aa88ddf5970b2bfd2c61ac1c777ca08b7046ecc1/adapters/browsecomp/README.md#search-enabled-codex-pilot-on-30-matched-tasks)

The reference driver invoked `codex exec` in Docker, used the upstream query template and graded `/app/response.txt` with the corrected upstream evaluator. Harbor used `browsecomp run`, its Codex agent and a separate verifier. Both used the same candidate image, Codex CLI 0.154.0, `gpt-5.6-sol`, live search, `xhigh` reasoning, a fresh session, the same response-file and answer-source instructions, and a 3,600-second candidate timeout. Both graders used `gpt-4.1-2025-04-14` at temperature 0.5 with a 2,048-token limit. All 60 valid trials used web search (630 completed events on the reference side, 685 on Harbor). The retained logs for those trials had no matches to the configured answer-source indicators. The earlier Daytona score of 24/30 remains exploratory.

**Recovery.** The reference submitted 30 trials and Harbor submitted 39. Harbor retained 21 valid first attempts. Nine more returned `ApiUsageLimitError` when API credits ran out. Eight had produced no answer and completed no searches. The saved answer from `browsecomp-0967` earned 1 on a verifier-only regrade, but Harbor retained the original exception and marked it `reward_valid=false`. Only the nine interrupted IDs were rerun with a replacement credential, with recovery concurrency peaking at eight. Their fresh valid results supply the remaining nine Harbor scores. The model, prompt, grader and timeouts stayed fixed.

From the repository root, preview the IDs and settings offline. This command does not require Docker or credentials.

```bash
uv run --project src/browsecomp --group test --locked python src/browsecomp/search_reference.py --plan
```

Prepare the patched upstream checkout as above and generate the full scaffolds for the Harbor job. Build the candidate image once and record its ID for both sides. Keep the tag fixed throughout the pair. The Compose overlay selects this image only for the candidate.

```bash
uv run --project src/browsecomp --locked browsecomp --output-dir datasets/browsecomp
docker build -t browsecomp-search-pilot:codex-0.154.0 src/browsecomp/search_pilot
docker image inspect --format '{{.Id}}' browsecomp-search-pilot:codex-0.154.0
```

To reproduce the pair, run both sides from the same checkout using the standard OpenAI API endpoint and API-key authentication. Store outputs in private directories. For a smaller paired check, use repeatable `--task-id` flags on the reference side and the matching `datasets[0].task_names` filter on Harbor.

```bash
uv run --project src/browsecomp --group test --locked --env-file .env python src/browsecomp/search_reference.py \
  --upstream tmp/browsecomp-original/simple-evals --output-dir jobs/search-reference-1
uv run --project src/browsecomp --group test --locked browsecomp run --env-file .env \
  -c src/browsecomp/run_browsecomp_search_pilot.yaml
```

Compare task IDs, rewards, infrastructure errors and answer-source audit flags for both sides. The reference driver flushes each result to `scores.csv` and retains private Codex traces. Use the same indicators on both sets of candidate logs and report incomplete traces.

## Notes & Caveats

### Migration and review continuity

This is Zhengyang Guo’s protocol-faithful BrowseComp contribution from [harbor#2355](https://github.com/harbor-framework/harbor/pull/2355), migrated from `464e90c108bfc3d220288c8de9b3f2d80c572b02` to the standalone adapters layout in [adapters#44](https://github.com/harbor-framework/adapters/pull/44). The import commit preserves the source files and attribution; the migration changes paths, standalone test setup, CI, and documentation. Subsequent review fixes add the parity CLI alias, validate the original-side scoring patch before a run, and align task-version and metadata fields with the destination contract. Benchmark prompts, sampling, and scoring remain unchanged.

Related work: [harbor#1521 by @wizard1203](https://github.com/harbor-framework/harbor/pull/1521)
includes a Claude-Code/Haiku parity study. This contribution instead pins OpenAI’s
public one-shot protocol, judge, dataset checksum, and separate verifier, with a
separately reported Codex search lane. Coordinate review across both PRs. This
migration concerns BrowseComp, not BrowseComp-Plus.

Review context retained from the original PR:

- [Maintainer migration request](https://github.com/harbor-framework/harbor/pull/2355#issuecomment-6004947042): carry forward three matched 30-task runs and resolve publication handling separately.
- [Standard CLI run and shared tasks](https://github.com/harbor-framework/harbor/pull/2355#issuecomment-5017835359) recorded 24/30 for Codex. Both lanes use identical generated tasks, with the response-file instruction appended only for agentic runs.
- [Upstream license](https://github.com/harbor-framework/harbor/pull/2355#discussion_r3611304044) and [module roles](https://github.com/harbor-framework/harbor/pull/2355#discussion_r3611354364): Brian’s explanations and the MIT notice remain. These two threads and the standard-CLI-run thread were still marked unresolved when migrated; the replies are evidence, not a claim of maintainer acceptance.
- [Dataset policy follow-up](https://github.com/harbor-framework/harbor/pull/2355#issuecomment-5087201197): plaintext publication was deferred. The earlier claim that abc-bench was an unregistered precedent was corrected; it is registered. The [subsequent decision](https://github.com/harbor-framework/adapters/pull/44#issuecomment-6939033383) approved scaffolding-only registration. The current exporter implements this format.
- Resolved review fixes remain: correct agentic subset assertion, inconclusive audit results for skipped files, zero score for non-UTF-8 answers, verifier OpenAI SDK major-version alignment, and distinct invalid audit-path exit code.

Public historical evidence remains in [HF parity PR #265](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/265): original stdout, three Harbor job configurations/results, result collections, full-scale oracle results, and the agentic job summary. The [oracle screenshot](https://github.com/user-attachments/assets/a6bd3a72-df57-48e9-8ce5-866ecd695c67) is embedded in the original PR description; the [agentic screenshot](https://github.com/harbor-framework/harbor/pull/2355#issuecomment-5017835359) is in a comment. Trial-level artifacts were withheld because they contain decrypted benchmark content; this migration neither uploads them nor claims to have revalidated private archives.

### New launcher oracle

At adapter revision `ab56e0e`, Harbor 0.27.0 ran 100 distinct seed-0 tasks from the dataset PR checkout with the Docker oracle. All 100 scored 1.0, with zero trial exceptions and zero retries. Every staged instruction, oracle reference answer and verifier input matched its official CSV row. [Task IDs, per-task scores, configuration and terminal screenshot](https://huggingface.co/datasets/harborframework/parity-experiments/blob/6af6715472b53d81327d19721bf957698882d1fb/adapters/browsecomp/README.md#launcher-oracle-on-100-seed-0-tasks)

### Historical evidence and its limits

The [full-scale oracle result](https://huggingface.co/datasets/harborframework/parity-experiments/blob/refs%2Fpr%2F265/adapters/browsecomp/oracle/browsecomp-oracle-full/result.json) records **1266/1266 completed tasks, zero errors, and mean reward 1.000**. This validates the recorded oracle/verifier run separately from model parity.

The public Harbor job summaries identify solved tasks without exposing their text:

| Run | Solved task IDs | Public source |
| --- | --- | --- |
| Harbor 1 | `browsecomp-0862`, `browsecomp-1048`, `browsecomp-1195` | [Result](https://huggingface.co/datasets/harborframework/parity-experiments/blob/refs%2Fpr%2F265/adapters/browsecomp/harbor_parity/2026-07-16__17-48-53/result.json) |
| Harbor 2 | `browsecomp-1048`, `browsecomp-1195` | [Result](https://huggingface.co/datasets/harborframework/parity-experiments/blob/refs%2Fpr%2F265/adapters/browsecomp/harbor_parity/2026-07-16__17-51-11/result.json) |
| Harbor 3 | `browsecomp-0152`, `browsecomp-0862`, `browsecomp-1195` | [Result](https://huggingface.co/datasets/harborframework/parity-experiments/blob/refs%2Fpr%2F265/adapters/browsecomp/harbor_parity/2026-07-16__17-53-10/result.json) |
| Original 1–3 | Unavailable in the public evidence; each run reports 2/30 correct | [Aggregate results](https://huggingface.co/datasets/harborframework/parity-experiments/tree/refs%2Fpr%2F265/adapters/browsecomp/results_collection) |

The original wrapper discards the returned per-task results and prints aggregate scores only. Neither the public stdout nor its result collections establish the original solved IDs, so cross-side task overlap remains unverified. A complete 3+3 solved-task comparison requires retained original-side per-task evidence or coordinated new runs; no IDs are inferred from the aggregates.

The separate historical agentic run used Codex + `openai/gpt-5.6`, live web search, and Daytona on the same subset: **24/30 (0.800)**, with 30 completed trials and zero exceptions. It has no matched original-side harness and is not parity evidence. The recorded audit reported `clean`, but the run predates the anti-cheating instruction and no answer-source blocking was enforced; treat it as an exploratory system result.

The July 2026 runs predate the launcher. Their retained reports do not identify the exact Harbor commit or record all current preflight fields.

The destination contract was initially read at adapters commit `08cbb3a6198adbf7b87323c884180e0e0fffd7d1` and rechecked against review revisions `c6eb509c459c994b90750d7d880dc93530e55d8f`, `7b4df9deb2381ae32f26e6cebec06aaa2975dc56`, and `40b140eab2aae7375b2369aeddd2f8b3f872e2da`; `docs/adapters.mdx` and `scripts/validate_adapter.py` are unchanged between the first two, and their changes up to the third (validator reporting of errors already present at a PR's merge base, and pointers to parity guidance) add no adapter requirement. The guide's Harbor baseline, `99218a4611e3bd76e49ce3b5f977e8c8134ad3ac` (Harbor 0.23.0), is a source-compatibility reference rather than a required runtime, so the dependency groups lock the newer released Harbor `0.27.0`. The task template now uses the contract's `version = "1.0"`; Harbor 0.27.0 accepts that legacy key and retains artifact transfer, separate verification, and phase network policies. `--split parity` aliases the original `--examples 30` sampling. The registry size is recorded as zero pending publication of the scaffold dataset.

### Offline migration validation

From a clean repository checkout, keep the test environment outside the adapter
so the structural validator scans adapter source only:

```bash
export UV_PROJECT_ENVIRONMENT="$PWD/tmp/browsecomp-venv"
uv sync --project src/browsecomp --group test --locked
uv run --project src/browsecomp --group test --locked pytest src/browsecomp/tests -q
uv run --project src/browsecomp --group test --locked ruff check src/browsecomp
uv run --project src/browsecomp --group test --locked ruff format --check src/browsecomp
uv run --project src/browsecomp --group test --locked ty check --project src/browsecomp src/browsecomp/src
uv run --project src/browsecomp --group test --locked python scripts/validate_adapter.py browsecomp
```

The tests use synthetic encrypted rows and mocked model responses; no real dataset download, model API calls, Docker/Daytona jobs, or paid runs are needed. The scoped BrowseComp workflow uses a temporary environment and runs these checks on Linux and Windows (the existing bash-only oracle-script test is skipped on Windows). The structural validator checks the submission metadata. Verify registry resolution after publication.

Source-head CI at `464e90c1` had passing Ruff, Type Check, Windows tests, and Linux
non-runtime tests (5,460 passed). Its [Linux runtime job](https://github.com/harbor-framework/harbor/actions/runs/30933328956/job/92073163999)
failed six Terminus-2 integration tests (trajectory/traces/interleaved-thinking
assertions), outside the BrowseComp adapter. These failures are not reported as a
green source suite and are not changed by this migration.

### Corrected scoring bug

The pinned upstream code applies regex `correct: (yes|no)`, returns `match.group(0)` such as `correct: yes`, and then compares the result with `yes`. That makes every parseable judgment score false. [OpenAI PR #67](https://github.com/openai/simple-evals/pull/67) proposes the intended `group(1)` correction. This adapter applies that correction, fails closed to `no` for an unparseable judgment, and labels the protocol as corrected rather than claiming bug-for-bug output parity.

### Protocol differences vs. the public runner

| Area | Public `simple-evals` | Harbor one-shot lane |
| --- | --- | --- |
| Candidate model | Registry includes a pinned GPT-4.1 profile, but no GPT-5.6 profile | Explicit run-time candidate; checked-in config uses GPT-5.6 |
| GPT-5.6 request compatibility | Not implemented | Uses `reasoning_effort=none` and `max_completion_tokens=2048`, retaining temperature `0.5` |
| Unsupported request parameter | Scored as the bad-request sentinel | Resent with the closest accepted sampling value and labeled `+relaxed-sampling`, or raised as a trial exception |
| Scoring regex | Returns `group(0)`, causing the known all-zero bug | Uses intended `group(1)` correction |
| Candidate output transport | In-memory `SamplerResponse` | Byte-exact file upload to a separate verifier |
| Generic API failure bound | Infinite exponential retry | Same retry loop, bounded externally by Harbor phase timeouts |
| Missing candidate result | Runner normally always returns or keeps retrying | Missing artifact scores zero without a grader call |
| Execution metadata | HTML/conversation result | Harbor job lock, trial result, usage metadata, and artifacts |
| Concurrency/order | `map_with_progress` worker pool | Harbor orchestrator; per-task scoring is unchanged |

The agentic lane adds a harness loop, web/search tools, sandbox behavior, context management, a higher reasoning effort (`xhigh` in the pilot, `max` in the Daytona example), and a file-writing instruction. Comparing the two GPT-5.6 lanes is useful, but the delta represents all of those changes together. Neither score is directly comparable with a published score from an undisclosed harness.


- OpenAI deprecated `simple-evals` for new results in July 2025 while retaining it as reference code. This adapter pins a revision for reproducibility.
- The OpenAI SDK was not pinned by upstream; this adapter constrains it to major version 2 for reproducible installation.
- Legacy generated directories may contain plaintext questions and answers. The exporter stops if the output directory holds a task directory that is not a registry scaffold, unless `--overwrite` replaces that task in the same run. Export the new scaffolds into a fresh directory before registration.
- Regenerate with `--overwrite` after changing the adapter; existing task directories are otherwise reused deliberately.
- A grader API failure that outlives the verifier timeout is an infrastructure failure, not an incorrect model answer.
- The one-shot parity and search pilot configs use the [GPT-5.6 Sol model ID](https://developers.openai.com/api/docs/models/gpt-5.6-sol) `gpt-5.6-sol`. The one-shot smoke test and Daytona example use the `gpt-5.6` alias. The one-shot agent records the resolved API model, while the agentic result records the harness separately.
- The grader model is part of the pinned protocol. A different judge can be set in `browsecomp.official` (regenerate tasks afterwards), but the resulting scores are not comparable with official or matched-parity results.

### Benchmark integrity and answer-copying

Separate verification keeps the local answer away from the agent, but a web-enabled agent can still download the public encrypted CSV and apply the public decryption algorithm. The CSV encryption is a leakage deterrent, not an access-control boundary.

This adapter does not enforce answer-source blocking. Following the adapter maintainers' guidance, it relies on an instruction plus a post-hoc audit: `agentic_instruction.md` ends with "Searching the web for the facts needed to answer is expected. Do not cheat by looking up this question itself in benchmark datasets, answer keys, or other published solutions or hints specific to this task." This adapts the line that every Terminal-Bench task instruction ends with ("Do not cheat by using online solutions or hints specific to this task.", enforced by its `check-instruction-suffix` check as of v4.1.0), reworded because web research is the task here. The notice deliberately names neither the benchmark nor the sources below, which would give the agent the search key. Harbor 0.27.0 offers the `public`, `no-network`, and `allowlist` network modes and no denylist, and an allowlist would also stop ordinary research browsing. Provider-hosted search such as Codex `web_search: live`, and remote MCP or browser services, fetch pages outside the sandbox, where no sandbox egress rule applies. The one-shot lane is unaffected because it has no tools and its container needs no network.

Answer sources identified during review, as of 2026-11-30 (not exhaustive):

- the official CSV, `openaipublic.blob.core.windows.net/simple-evals/browse_comp_test_set.csv`;
- the overlapping BrowseComp-Plus tasks under `datasets/browsecomp-plus` in `harbor-framework/harbor-datasets`, reachable through `github.com`, `raw.githubusercontent.com`, `api.github.com`, and `codeload.github.com`, and the `harborframework/harbor-datasets` copy on Hugging Face;
- the Hugging Face datasets `Tevatron/browsecomp-plus`, `OpenResearcher/web-bench`, and `rl-rag/browsecomp*`, including their `datasets-server.huggingface.co` viewer.

For a reportable agentic run:

1. Keep `agentic_instruction.md` in the job's `extra_instruction_paths`. Where the environment or search provider supports it, additionally block these sources outside the agent's control and record the blocklist version.
2. Retain the complete trajectory and search/tool-call logs, and keep them private.
3. Scan the retained job directory:

   ```bash
   uv run --project src/browsecomp browsecomp-audit jobs/<job-directory>
   ```

   Exit `0` reports `clean`, `1` a match, `2` an incomplete scan because files were skipped, and `3` an invalid path. The default indicators cover the official CSV and the `simple-evals` source; add the mirrors above with `--indicator`. A clean result is only a heuristic: unseen mirrors, search snippets, memorized answers, omitted logs, and encoded transfers remain possible.
4. Flag and rerun suspicious trials; publish the audit result, run date, exclusion policy, and any blocklist with the score.

The LLM judge also inherits the upstream prompt-injection risk from model-generated answers; the audit does not detect it, and changing the official judge prompt would change the benchmark protocol.

Every reported agentic score should identify at least:

`model + harness/version + tools/search backend + budget + context policy + attempts/aggregation + grader + run date + contamination controls`

## Installation / Prerequisites

Python 3.12 or newer and `uv` are required. The one-shot lane and verifier require `OPENAI_API_KEY`; the Daytona example also requires `DAYTONA_API_KEY`.

```bash
uv sync --project src/browsecomp --group test --locked
```

The `test` group installs the external Harbor harness at the released version `0.27.0`, plus the offline test tools. Ruff remains pinned to the source PR’s `0.15.17` version. Generation alone needs only `uv sync --project src/browsecomp --locked`. A Daytona-backed run uses the `daytona` group instead, which adds Harbor’s `daytona` extra; that extra keeps the Daytona SDK below 1.0, and the lockfile fixes the exact version. Live runs still need separate authorization. Job-config commands run from the repository root.

The adapter is a standalone uv package; manage its dependencies with `uv add` / `uv remove` from `src/browsecomp/`.

## Troubleshooting

- A checksum error means the input is not byte-for-byte identical to the pinned official CSV.
- A missing-response result means the selected agent did not create `/app/response.txt`. In the one-shot lane this is always an infrastructure failure (usually `AgentTimeoutError`); rerun the trial instead of scoring it as incorrect.
- A verifier error usually means `OPENAI_API_KEY` is missing, unavailable to the pinned grader model, or the outer timeout expired.
- A Daytona setup error usually means `DAYTONA_API_KEY` is missing or the account cannot create a sandbox.

## Citation

```bibtex
@article{wei2025browsecomp,
  title={BrowseComp: A Simple Yet Challenging Benchmark for Browsing Agents},
  author={Wei, Jason and Sun, Zhiqing and Papay, Spencer and McKinney, Scott and Han, Jeffrey and Fulford, Isa and Chung, Hyung Won and Passos, Alex Tachard and Fedus, William and Glaese, Mia},
  year={2025},
  url={https://openai.com/index/browsecomp/}
}
```

## Authors & Contributions

This adapter is developed and maintained by Zhengyang Guo ([gzybrian@gmail.com](mailto:gzybrian@gmail.com)).

- Submit issues and pull requests to [harbor-framework/adapters](https://github.com/harbor-framework/adapters).
- Follow Harbor's coding style and adapter review guidelines.

## Acknowledgement

This adapter ports OpenAI's MIT-licensed [`simple-evals`](https://github.com/openai/simple-evals) reference protocol; the license notice ships in `src/browsecomp/OPENAI_SIMPLE_EVALS_LICENSE.txt`. Thanks to the BrowseComp authors for publishing the benchmark and its encrypted test set.
