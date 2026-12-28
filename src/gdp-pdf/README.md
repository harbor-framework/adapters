# GDP.pdf → Harbor Adapter

## Overview

GDP.pdf tests whether a model can answer professional questions from real PDF documents. Each task pairs a question from a working professional with one PDF (filings, engineering drawings, datasheets, policies, clinical papers and similar) and is graded against an expert-written rubric.

- **Source:** 100 tasks across 10 domains: construction, engineering, finance & investing, healthcare, HR, insurance, legal, manufacturing & supply chains, real estate, and STEM research (7 to 15 tasks each). The language is English.
- **This adapter:** 99 tasks. legal-03 is excluded because two of its rubric points contradict each other, so no answer can pass both (see [Notes & Caveats](#notes--caveats)).
- **Rubrics:** 1,269 rubric points across the 99 tasks, 3 to 30 per task (median 11).
- **Data:** Surge's Hugging Face dataset is no longer public, so the adapter reads a public copy, `cloudybean/GDP.pdf`, pinned at revision `1b73b865` with the parquet's sha256 checked. This is the September 2026 version, MIT licensed.
- **Version:** GDP.pdf v1.0, Surge's harness at commit [`7a72a51`](https://github.com/surge-ai/gdp-pdf/tree/7a72a514a6ab19c90babb00adc817e4ae86b9c1b). Surge replaced it with v1.1 on 2026-12-08, which has only 2 public tasks; see [Which version](#which-version).
- **Main change for agents:** the original harness attaches the PDF to a single model call. Here the PDF sits in the container at `/workspace/document.pdf` and the agent writes its answer to `/workspace/answer.md`. Grading uses Surge's judge prompt, schema and pass rule, with a few small differences listed under [Notes & Caveats](#notes--caveats).

## What is GDP.pdf?

GDP.pdf is a benchmark from Surge AI ([paper](https://arxiv.org/abs/2607.11192), [leaderboard](https://surgehq.ai/benchmarks/gdp-pdf)) that measures grounded, multimodal reasoning over professional documents. The questions and rubrics were written by 78 domain experts. In the original setup (v1.0) the PDF is attached to the prompt, the model answers once with no tools, and an LLM judge (Gemini 3.5 Flash) grades each rubric point separately, seeing only the response and that one criterion. It reports two metrics:

- `all_pass`: the share of tasks where every rubric point passes. This is the headline number.
- `mean_criteria`: the share of rubric points passed, averaged over tasks.

### Which version

This adapter follows GDP.pdf v1.0: Surge's harness at commit [`7a72a51`](https://github.com/surge-ai/gdp-pdf/tree/7a72a514a6ab19c90babb00adc817e4ae86b9c1b) (an Inspect eval with no agent), with the 100 tasks from its Hugging Face dataset. Wherever this README says "the original" or "Surge's harness", it means that version.

On 2026-12-08 Surge replaced it with v1.1 ([`9a4a907`](https://github.com/surge-ai/gdp-pdf/tree/9a4a9079db7bec10c9c7735ac508d4ebdcab3c44)). v1.1 is a Harbor-format harness that runs agents through the OpenHands SDK and grades with an agent judge (OpenCode running `gemini-3.8-flash`). Its repository ships only 2 sample tasks. Its README points to a Hugging Face dataset, `surgeai/GDP.pdf-v1.1`, but that dataset isn't public: on 2026-12-15 Hugging Face answered 401 for it, and it wasn't among `surgeai`'s listed datasets. v1.0 is the only version with all of its tasks public, so the adapter stays on it.

## Adapter Features

- **Task data from a pinned source.** The adapter downloads the parquet and PDFs from the pinned Hugging Face revision and checks the parquet's sha256 before generating anything.
- **PDF tools in the container.** The image is `python:3.12-slim` plus `poppler-utils` (`pdftotext`, `pdftoppm`), because 9 of the 100 PDFs are scans with no text layer and need to be rendered as images.
- **Pinned image.** The Dockerfile pins the base image by digest to the `python:3.12-slim` build (Python 3.12.16) that every run here used. The judge's virtualenv pins `openai==1.109.1` and the 15 packages it pulls in to the versions pip resolved when the parity images were built (the same set on any date from 2026-11-11 to 11-16). Only `poppler-utils` still comes from Debian's archive at build time.
- **Surge's grader, ported without Inspect** (`tests/grader.py`):
  - the judge prompt and JSON schema are verbatim (the prompt is filled in one pass; see Grading differences);
  - one judge call per rubric point, and the judge sees only the answer and that criterion;
  - strict parsing with 4 retries;
  - a point passes when its score rounds to at least 1 at 4 decimals;
  - like Surge's scorer, the parse accepts any decimal score, so keeping scores to "0" and "1" relies on the judge API enforcing the JSON schema. Through an endpoint that ignores `response_format`, a score of "2" or "0.99995" would pass a point, and a score that can't be rounded to 4 decimals ("NaN", "Infinity", or 1e24 and above) would end grading with a verifier error. All 7,110 scores the judge gave in the Harbor runs here (543 graded trials) were "0" or "1".
- **Rewards.** `reward.json` holds `reward` (1.0 if every point passes, else 0.0, which is `all_pass`) and `mean_criteria`.
- **Grading in a separate container.** The verifier runs with `environment_mode = "separate"`: Harbor grades in a fresh container from the same image and copies in only `answer.md`, so nothing the agent changes can affect grading.
- **No leaks to the agent.** Task names look like `hr-03` (domain plus number). Upstream ids, the benchmark name and links are kept out of everything the agent sees.
- **Parity subset.** `--split parity` generates the 30 tasks used for parity.

## Generated Task Structure

```
gdp-pdf/
├── hr-03/
│   ├── task.toml                 # Task config: 1 CPU, 4 GB RAM, 30 min agent / 15 min verifier timeouts
│   ├── instruction.md            # The expert's question, plus where the PDF is and where to write the answer
│   ├── environment/
│   │   ├── Dockerfile            # python:3.12-slim + poppler-utils + the judge's virtualenv
│   │   └── document.pdf          # The task's PDF
│   ├── solution/
│   │   ├── solve.sh              # Copies the oracle answer to /workspace/answer.md
│   │   └── answer.md             # Oracle answer (empty unless generated with --oracle-dir)
│   └── tests/
│       ├── test.sh               # Runs grader.py
│       ├── grader.py             # Rubric grader (one judge call per point)
│       └── rubric.json           # The task's rubric points
```

Adapter code layout:

```
src/gdp-pdf/
├── README.md
├── adapter_metadata.json
├── oracle_answers.sha256         # sha256 of the 99 published oracle answers (see Oracle answers)
├── parity_experiment.json
├── pyproject.toml
├── run_gdp-pdf.yaml
├── scripts/                      # build_oracle.py (draft-and-grade loop), oracle_prompts/ (oracle writer and checker instructions),
│                                 # check_parity_trajectories.py (no parity agent touched the grader)
├── tests/                        # grader, naming, parity-split, generation, oracle-builder and trajectory-check tests
└── src/gdp_pdf/
    ├── __init__.py
    ├── adapter.py                # GdpPdfAdapter: download, name, filter, render tasks
    ├── main.py                   # CLI
    └── task-template/            # task.toml, instruction.md, environment/, solution/, tests/
```

## Run Evaluation / Harness

Once the dataset is published to the Harbor registry (the [harbor-datasets PR #283](https://github.com/harbor-framework/harbor-datasets/pull/283) is pending), it can be run by name with `harbor run -d`. Until then, generate the tasks locally (see [Usage](#usage-create-task-directories)) and run them from the repository root.

The verifier needs judge credentials in the environment: `OPENAI_API_KEY`, `OPENAI_BASE_URL` (any OpenAI-compatible endpoint that serves the judge, e.g. Gemini's `https://generativelanguage.googleapis.com/v1beta/openai/`) and optionally `JUDGE_MODEL` (default `gemini-3.5-flash`).

```bash
# From the registry, once the dataset PR is merged
harbor run -d gdp-pdf/gdp-pdf -a claude-code -m "anthropic/claude-haiku-4-5"

# Oracle on the full dataset (default job config)
harbor run -c src/gdp-pdf/run_gdp-pdf.yaml

# Any Harbor agent on a locally generated dataset
harbor run -p datasets/gdp-pdf -a claude-code -m "anthropic/claude-haiku-4-5"

# One task
harbor run -p datasets/gdp-pdf -i hr-03 -a claude-code -m "anthropic/claude-haiku-4-5"

# Resume a job
harbor job resume -p /path/to/jobs/directory
```

Results go to `jobs/` by default. The oracle only works on tasks generated with `--oracle-dir` (see Notes & Caveats).

## Usage: Create Task Directories

```bash
cd src/gdp-pdf
uv run gdp-pdf --output-dir ../../datasets/gdp-pdf

# With oracle answers, so the oracle agent can run
uv run gdp-pdf --output-dir ../../datasets/gdp-pdf --oracle-dir /path/to/oracle-answers

# Only the 30-task parity subset
uv run gdp-pdf --split parity --output-dir ../../datasets/gdp-pdf-parity
```

Available flags:
- `--output-dir` — Directory to write generated tasks (defaults to `datasets/gdp-pdf` at the repo root)
- `--limit` — Generate only the first N tasks
- `--overwrite` — Overwrite existing tasks
- `--task-ids` — Only generate these tasks (Harbor names like `hr-03`, or upstream task ids)
- `--split` — `full` (default, all 99 tasks) or `parity` (the 30-task parity subset)
- `--oracle-dir` — Oracle answers: the published dataset's `datasets/gdp-pdf` folder (`<task>/solution/answer.md`), or files named `<task>.md` or `<upstream task_id>.md` (as `scripts/build_oracle.py` writes them)

The generated tasks take about 450 MB, almost all of it PDFs.

## Comparison with Original Benchmark (Parity)

GDP.pdf v1.0's own harness (an Inspect eval) sends the PDF to a model in one call and has no agent, so this is Scenario 2. The [fork](https://github.com/Pranavv-dev/gdp-pdf/tree/e5d8896baa227f29db934d4f1a5ddbefb4774dc9) adds an agent mode that launches Claude Code exactly the way Harbor 0.25.0's `claude-code` agent does: the same binary, env vars, setup and command. Both sides grade with the same judge (`gemini-3.5-flash`) and Surge's rubric prompt, one judge call per rubric point.

Parity ran on 30 of the 99 tasks, 3 per domain, picked with `random.Random(0)` over the domains in sorted order. `uv run gdp-pdf --split parity` generates exactly these tasks. Each side ran a 5-task sanity check and then 3 runs, one task at a time.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| claude-code@2.1.311 | claude-haiku-4-5 | mean_criteria (%) | 3 | 30 (of 99) | 60.21 ± 0.35 | 59.57 ± 2.76 |
| claude-code@2.1.311 | claude-haiku-4-5 | all_pass (%) | 3 | 30 (of 99) | 6.67 ± 0.00 | 8.89 ± 1.11 |

Scores are mean ± sample SEM over the 3 runs. Per run, mean_criteria was 60.73 / 60.36 / 59.55 on the original side and 64.60 / 55.07 / 59.03 on Harbor; all_pass was 6.67 on every original run and 10.00 / 10.00 / 6.67 on Harbor. The run ranges overlap for both metrics. No trial errored on either side (90 per side). Full details are in `parity_experiment.json`.

Parity and oracle artifacts: [harborframework/parity-experiments#285](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/285). That repository is over the Hub's file limit, so for now the files are in [PranavVashistha/gdp-pdf-parity-experiments](https://huggingface.co/datasets/PranavVashistha/gdp-pdf-parity-experiments/tree/16d636f06c62571bfc951c85ad401ba98c94e8cc) in the same layout, pinned at revision `16d636f`. They'll move to #285 once that repository accepts uploads.

**Links:** original benchmark [surge-ai/gdp-pdf @ 7a72a51 (v1.0)](https://github.com/surge-ai/gdp-pdf/tree/7a72a514a6ab19c90babb00adc817e4ae86b9c1b); parity fork [Pranavv-dev/gdp-pdf @ e5d8896](https://github.com/Pranavv-dev/gdp-pdf/tree/e5d8896baa227f29db934d4f1a5ddbefb4774dc9); dataset PR [harbor-framework/harbor-datasets#283](https://github.com/harbor-framework/harbor-datasets/pull/283); parity PR [harborframework/parity-experiments#285](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/285); adapter PR [harbor-framework/adapters#91](https://github.com/harbor-framework/adapters/pull/91).

**Metrics** (Surge's two):
- `mean_criteria`: for each task, the fraction of rubric points the judge passes, averaged over tasks. Harbor writes it to `reward.json` as `mean_criteria`.
- `all_pass`: the share of tasks where every rubric point passes. This is Harbor's `reward` (1.0 or 0.0 per task).

**Reproduce the original side** with the fork at commit `e5d8896`. The runs used `5dfa939`; `e5d8896` only adds the parity section of the fork's README (the setup) and `parity_subset.tsv`. In short:

```bash
git clone https://github.com/Pranavv-dev/gdp-pdf && cd gdp-pdf && git checkout e5d8896
# CLAUDE_BIN_DIR = dir with the linux-arm64 claude 2.1.311 binary
# ANTHROPIC_API_KEY / ANTHROPIC_BASE_URL for the agent, PPAPI_API_KEY / PPAPI_BASE_URL for the judge
uv run inspect eval src/gdp_pdf/agent_task.py@gdp_pdf_agent \
  --model anthropic/claude-haiku-4-5 \
  -T agent_model=claude-haiku-4-5 -T agent_version=2.1.311 \
  -T judge_model=openai-api/ppapi/gemini-3.5-flash \
  --max-samples 1 --sample-id "$(cut -f2 parity_subset.tsv | paste -sd, -)"
```

**Reproduce the Harbor side:**

```bash
cd src/gdp-pdf
uv run gdp-pdf --split parity --output-dir ../../datasets/gdp-pdf-parity
cd ../..
# ANTHROPIC_API_KEY / ANTHROPIC_BASE_URL for the agent
# OPENAI_API_KEY / OPENAI_BASE_URL for the judge, JUDGE_MODEL=gemini-3.5-flash
harbor run -p datasets/gdp-pdf-parity -a claude-code -m anthropic/claude-haiku-4-5 \
  --ak version=2.1.311 -n 1
```

The parity runs used Harbor 0.25.0 (commit `fdba28f`) and also bind-mounted the same `claude` 2.1.311 binary read-only at `/root/.local/bin`, so Harbor skipped downloading it in every container. To reproduce them exactly, add that mount to the job config (`environment.mounts`, Harbor 0.25.0 syntax). The full job config is `config.yaml` in the parity upload, where this block appears commented out without the local path (the upload's other job and trial files, such as `config.json`, `lock.json`, `result.json` and `trial.log`, still contain the local paths of the machine that ran them):

```yaml
environment:
  type: docker
  mounts:
    - type: bind
      source: /path/to/claude-code-2.1.311   # directory holding the claude binary
      target: /root/.local/bin
      read_only: true
```

**Notes on the parity runs:**
- **Model ID.** The guide asks for a dated model ID, but the 2077AI API only serves the alias `claude-haiku-4-5`; the dated `claude-haiku-4-5-20251001` returns `model_not_found`. Both sides used the same alias through the same API on the same day (2026-11-15, UTC). The responses name only the alias (all 565 agent steps in Harbor's trajectories say `claude-haiku-4-5`), so which snapshot served the runs isn't recorded. If the alias is later pointed at a newer model, a rerun may not reproduce these numbers. That is a reproducibility limit of these runs, not something the adapter can pin. The same holds for the judge: `gemini-3.5-flash`, the default `JUDGE_MODEL`, is also an undated alias, so future rewards depend on the model it points to. Both parity sides called it through the same API on the same day.
- **Same grading.** Harbor's run-1 answers were re-graded with Surge's own scorer: 64.89%, against 64.60% from Harbor's grader. 98.2% of rubric points (449/457) got the same verdict.
- **Run-to-run spread.** Harbor's mean_criteria runs span 9.5 points (55.07 to 64.60) against 1.2 on the original side, with the same agent launch on both. The re-grading check above rules out the grader, so the spread is agent-side variance, which 3 runs on 30 tasks cannot pin down. The means differ by 0.64 points and the run ranges overlap.
- **Agent cost.** The original side's agent cost 0.85-0.92x Harbor's. Settings, turns and tool calls match; the difference comes from prompt-cache misses at the API proxy ($1.97 over 90 task-runs) and doesn't change scores.
- **Grader container differs from the shipped one.** The 3 parity runs graded inside the agent's container. Afterwards the verifier moved to its own container (`environment_mode = "separate"`), which is what this adapter ships. So the parity scores above were produced before that change: same grading, but not the shipped isolation. Parity was not re-run in full; the oracle was (see Oracle answers: 97/99 on the full run, then the 2 reworded answers passed). What supports carrying the scores over:
  - **Grading logic is the same.** Since parity, `grader.py` has changed in two ways that can affect a score: it reads `answer.md` with `errors="replace"`, and it fills the judge prompt in one pass (see Grading differences). Neither changes any parity score: all 90 parity answers are valid UTF-8, and none contains `{{`, so every judge prompt is the same as before. Its other changes are comments and an explicit `encoding="utf-8"` on its file reads and writes, which the image already used by default (its locale is `C.UTF-8`). And the scores themselves hold up: Surge's own scorer agrees with Harbor's grader on 449 of 457 rubric points (see Same grading above).
  - **What the agent sees is byte-identical.** Regenerated tasks differ from the parity tasks only in `task.toml` (authors, `environment_mode` and comments), `grader.py` and the Dockerfile; the instruction and PDF are the same. The Dockerfile change only pins what the parity builds used: the base image by digest and the judge's packages by version (see Pinned image).
  - **No parity agent went near the grader.** The shared setup could be gamed in principle: the tamper probe in the parity upload (`checks/tamper-test`) scores 1.0 with a shared grader and 0.0 with a separate one. But [`scripts/check_parity_trajectories.py`](scripts/check_parity_trajectories.py) finds no tool call in any of the 90 parity trajectories (469 calls) that names a grader path, gives a file or search path outside `/workspace` and `/tmp` (after resolving `..`), or runs a shell command on a path outside `/workspace`, `/tmp` and `/dev`. It only checks absolute paths: a relative path such as `../usr`, or one through `~` or `$HOME`, gets past it. A separate search of the same 469 calls found none of those (the only `~` characters are "approximately" signs inside text the agent wrote). The 23 shell commands are also listed by its `--show-bash` option for a manual read. Run it on the upload's job folders to check.
  - **A 5-task spot check under the shipped config.** Same agent launch, model, judge, API key and Harbor 0.25.0 as parity, adapter commit `e584097`, run on 2026-12-04 (UTC), 2 trials at a time (parity ran 1). The 5 tasks were picked with `random.Random(0).sample` from the 30 parity tasks. All 5 trials graded in the separate container, with 0 errors. Each task's score falls within the range of its 6 parity scores (3 per side). Over the 5 tasks, mean_criteria was 71.7%: Harbor's parity runs on the same tasks gave 81.0 / 65.7 / 62.0 and the original's 70.7 / 63.3 / 69.3. all_pass was 1/5: Harbor's runs gave 2/5, 1/5, 1/5 and the original's 1/5 each. One run on 5 tasks can't measure parity; it shows the shipped setup runs end to end with a real agent and lands in the same range. It cost $1.31.

    | Task | Spot check (separate grader) | Harbor parity runs | Original runs |
    |---|---|---|---|
    | hr-03 | 83.3 | 80.0 / 70.0 / 76.7 | 86.7 / 83.3 / 80.0 |
    | hr-08 | 100 | 100 / 100 / 100 | 100 / 100 / 100 |
    | real-estate-02 | 50.0 | 50.0 / 50.0 / 50.0 | 50.0 / 50.0 / 50.0 |
    | stem-research-06 | 75.0 | 75.0 / 58.3 / 83.3 | 66.7 / 58.3 / 66.7 |
    | stem-research-07 | 50.0 | 100 / 50.0 / 0.0 | 50.0 / 25.0 / 50.0 |

    mean_criteria per task, in %.
- **Attempts not counted.** A 5-task sanity check and a first full run (stopped at original 33/99, Harbor 36/99) used Inspect's own Claude Code wrapper on the original side, which used about 40% more tokens. They were replaced by the Harbor-identical launch, which passed its own 5-task sanity check (one earlier attempt failed to start its container). All attempts are listed in the parity upload.
- **Cost.** About $81 on the 2077AI key for parity, judge included; the 3 counted runs cost $55.72.

## Notes & Caveats

**Excluded task.** legal-03 asks for two lists, but two of its rubric points each say the response should "only identify" one of them. The judge scores one point at a time, so any complete answer fails one of the two. Seven different answer layouts were tried, and each failed at least one "only" point. The rubric is the same in every public copy of the dataset, so the flaw is upstream, and no model can pass this task in Surge's harness either. It is listed in `EXCLUDED_TASKS` in `adapter.py`; every other task keeps its name.

**Oracle answers.** GDP.pdf ships rubrics but no reference answers, so the oracle answers were written with AI help. Most steps were run by hand with Claude Code, so they can't be re-run from this repo end to end:
- A Claude Code subagent drafted each answer from the question, the PDF (page images for the scanned ones) and the rubric. Its instructions are in `scripts/oracle_prompts/writer.md`.
- The task's own grader judged the draft, and failed points went back with the judge's reasoning. An answer was accepted only after passing every point 3 times in a row.
- A second subagent checked every claim in each answer against the PDF pages, since the judge never sees the PDF (`scripts/oracle_prompts/verifier.md`). About 25 answers had small errors (wrong page numbers, an overstated sentence, a misread chart value); they were fixed by hand and graded again.
- `scripts/build_oracle.py` automates only the draft-and-grade loop, with an API model working from the PDF's extracted text. It is not how the shipped answers were made and gives first drafts, which still need the claim check above. It skips excluded tasks.
- With the separate grader, the full oracle run passed 97 of 99 tasks. On 22 tasks some rubric points disagree with the PDF, and the oracle answers follow the rubric; they are listed below under **Rubric points that disagree with the PDF**. manufacturing-supply-chains-09 and stem-research-08 each failed one "should avoid" rubric point; those two answers were reworded. Each reworded answer passed every rubric point in 3 gradings in a row with the task's own grader, as every answer had to while being written, and then passed in Harbor. All three Harbor jobs (`oracle/separate-grader/`: `full-99`, `rerun-msc-09-stem-08`, `rerun-stem-08`) and the 3-grading logs (`oracle/separate-grader/reworded-answer-gradings/`) are in the parity upload, and the shipped answers are the reworded ones.
- The answers are not in this repo. They ship with the published dataset, and the adapter takes them with `--oracle-dir <harbor-datasets>/datasets/gdp-pdf`. The exact answers that were tested are in the dataset PR at a fixed commit: [`datasets/gdp-pdf/<task>/solution/answer.md` @ `5057283`](https://github.com/Pranavv-dev/harbor-datasets/tree/5057283a4c8477d9ed0ed34aa20a446e516af779/datasets/gdp-pdf). Tasks generated without them have an empty `answer.md`, so the oracle fails on them.
- [`oracle_answers.sha256`](oracle_answers.sha256) ties the published answers to the tested ones. It lists the sha256 of all 99 published `answer.md` files. Each hash equals the `artifacts/workspace/answer.md` of a separate-grader oracle trial that scored 1.0: 97 in `full-99`, manufacturing-supply-chains-09 in `rerun-msc-09-stem-08` and stem-research-08 in `rerun-stem-08`. To check a copy of the dataset: `cd <harbor-datasets>/datasets/gdp-pdf && shasum -a 256 -c <this adapter>/oracle_answers.sha256`.

**Rubric points that disagree with the PDF.** While building the oracle, some rubric points turned out to expect things the PDF doesn't support. The oracle answers follow the rubric so they still pass, but a correct agent can lose points on these:
- The rubric expects something the PDF contradicts:
  - construction-05: says roof pitch, foundation and framing details are missing, but sheets S1, SD1 and SPEC contain them.
  - construction-07: a "recessed ceiling speaker" that isn't labelled anywhere.
  - finance-investing-04: −87.0% where the PDF's figures give −86.6%.
  - finance-investing-05: says cost of goods sold rose, but it fell 2%.
  - finance-investing-07: 1,000 bps where the PDF gives 100 bps.
  - finance-investing-08: treats a year-to-date figure as Q2; the credit-card record is actually Q3 2011.
  - healthcare-08: PESI 138 as Class IV, but Table 6 puts it in Class V.
  - hr-02: 42 days, but the service bracket gives about 36.
  - insurance-02: a definition the policy text actually meets.
  - legal-01: cites two cases that are not in the PDF.
  - manufacturing-supply-chains-09: part 316L616, but the PDF prints 361L616.
  - real-estate-10: A-coil replaced in 2020, but the PDF says 9/2022.
  - stem-research-02: 40–60%, but the figure shows about 51–65%.
- The rubric relies on readings the PDF doesn't clearly support: engineering-03 (chart values), hr-08 ("paid" leave isn't stated), insurance-05 (an assumed payment date), insurance-09 (hail damage not visible in the photo), real-estate-04 (what "Pending" means).
- The rubric's rounding doesn't match the PDF's numbers. In manufacturing-supply-chains-06 the four bonus totals have no range and no single rounding rule gives all of them, so an exactly computed answer can be a cent or two off. In manufacturing-supply-chains-08 and real-estate-08 the answers stay within the rubric's ranges.
- manufacturing-supply-chains-05 can't be fully done as asked: not every quantity fits in the required time window. The oracle answer schedules what fits and lists the shortfall.

**Points the judge reads inconsistently.** Some "only" and "avoid" points occasionally flip between runs on the same answer. construction-08, manufacturing-supply-chains-09 and stem-research-08 each needed their oracle answer reworded to pass reliably: in each, a required value or label looked to the judge like the thing an "avoid" point forbids.

**Grading differences from Surge's harness.**
- An empty, whitespace-only or missing `answer.md` scores 0 without calling the judge. Surge's harness would send the empty string to the judge.
- If a rubric point can't be scored after every retry, the verifier exits without writing a reward, so the trial shows as a verifier error. Surge's scorer instead leaves such a response out of `all_pass` and computes its `mean_criteria` over the points that were scored.
- A judge API error (a timeout, rate limit or connection error still failing after the OpenAI client's own retries) also ends grading for the whole trial, the same way: no reward, a verifier error. `grader.py` retries only judge output that fails to parse.
- The judge prompt is filled in one pass. Surge's scorer puts the answer into the template first and the criterion second, so an answer that contains the text `{{ rubric.criterion }}` gets the criterion pasted into it before the judge sees it. Here the answer always reaches the judge verbatim. For any answer without that text the prompt is identical to Surge's: none of the 90 parity answers (on either side) or the 99 oracle answers contains `{{`.
- How Harbor's job mean treats a trial without a reward depends on the version: Harbor 0.25.0 (`aggregate_reward_dicts`) counts it as 0 for both `reward` and `mean_criteria`, and from 0.26.0 it is left out of the mean. Either way, re-run such trials before reading a job's numbers. None of the counted parity trials, oracle runs or the spot check had one.

**Agent vs single completion.** An agent reading a PDF from disk with command-line tools is a different test from a model receiving the PDF natively in one call. Harbor scores are not comparable with the public leaderboard.

**Residual risks.**
- The agent has network access (it needs the model API), and the rubrics are public on Hugging Face, including in `cloudybean/GDP.pdf`, the copy this adapter pins. An agent that found them could write its answer to the rubric. The instruction doesn't name the benchmark, and the rubric never enters the agent's container.
- The judge sees only the answer and one criterion, never the question or the PDF, so an answer that addresses the judge directly (for example, claiming it meets the criterion) could sway a verdict. This comes from Surge's harness, which grades the same way. The agent can't change the grader itself, which runs in a separate container.

## Installation / Prerequisites

- Docker, installed and running.
- Harbor 0.25.0 or later. The tasks grade in a separate container (`[verifier] environment_mode = "separate"` with the top-level `artifacts` list in `task.toml`), and the verifier container is built from `environment/`, since `tests/` has no Dockerfile. Harbor 0.22.0 and 0.23.0 build the separate verifier from `tests/` only, so every trial would fail there. 0.24.0 is the first release that falls back to `environment/`, but it wasn't tested. Every run here (parity, oracle, spot check) used 0.25.0 (commit `fdba28f`). `schema_version` is the key name Harbor uses (it renames an older `version` key to it).
- Python 3.12+ and `uv`. Install the adapter's dependencies with:
  ```bash
  cd src/gdp-pdf
  uv sync
  ```
- Network access to Hugging Face to download the dataset (about 450 MB of PDFs).
- API keys:
  - for the agent, e.g. `ANTHROPIC_API_KEY` for Claude Code;
  - for the judge: `OPENAI_API_KEY`, `OPENAI_BASE_URL` and optionally `JUDGE_MODEL` (see [Run Evaluation](#run-evaluation--harness)).

## Troubleshooting

- **Every trial ends in a verifier error.** The judge settings are probably missing: `OPENAI_API_KEY` and `OPENAI_BASE_URL` must be set on the host, because `[verifier.env]` in `task.toml` passes them in. An unset `OPENAI_BASE_URL` reaches the verifier as an empty string (`task.toml` passes `${OPENAI_BASE_URL:-}`), which leaves the judge with no endpoint at all, so set it even for OpenAI's own API (`https://api.openai.com/v1`).
- **An occasional verifier error on one task.** Either the judge's output for a rubric point failed to parse 5 times in a row, or a judge API call failed (a timeout, rate limit or connection error) after the OpenAI client's own retries. Only parse failures are retried by `grader.py`; an API error ends grading for that trial. Re-run that task.
- **Oracle fails with "No reference answer for this task".** The tasks were generated without `--oracle-dir`.
- **Agents struggle with some PDFs.** 8 of the 99 PDFs are scans with no text layer, so `pdftotext` returns nothing. Agents need `pdftoppm` to render pages as images.

## Citation

```bibtex
@misc{garre2026gdppdfbenchmarkinggroundedmultimodal,
      title={GDP.pdf: Benchmarking Grounded Multimodal Reasoning over Professional PDF Documents},
      author={Suhaas Garre and Emily Ritchie and Sushant Mehta and Edwin Chen},
      year={2026},
      eprint={2607.11192},
      archivePrefix={arXiv},
      primaryClass={cs.CV},
      url={https://arxiv.org/abs/2607.11192},
}
```

## Authors & Contributions

- **Adapter:** [@Pranavv-dev](https://github.com/Pranavv-dev) (Pranav Vashistha).
- **Benchmark:** Surge AI (see [Citation](#citation)).
- **AI use:** Claude Code wrote most of the adapter code and tests, drafted and checked the oracle answers, and ran the parity experiments; the author reviewed the results.
- Issues and improvements are welcome via the adapters repository.

## Acknowledgement

API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).
