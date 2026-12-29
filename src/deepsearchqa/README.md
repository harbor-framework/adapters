## DeepSearchQA → Harbor Adapter

## Overview

This adapter converts **DeepSearchQA** (Google DeepMind) into Harbor tasks.

- **Size:** 900 tasks — one per row of `DSQA-full.csv` (the single `eval` split). No prompts are excluded.
- **Domains:** 17 `problem_category` values (e.g. Politics & Government, Media & Entertainment, Education, Geography, ...).
- **Answer types:** `Set Answer` (~65%, an exhaustive list of entities) and `Single Answer`.
- **Source:** [huggingface.co/datasets/google/deepsearchqa](https://huggingface.co/datasets/google/deepsearchqa) (Apache-2.0); leaderboard on [Kaggle](https://www.kaggle.com/benchmarks/google/dsqa/leaderboard); paper [arXiv:2601.20975](https://arxiv.org/abs/2601.20975).
- **Main adaptation:** the original harness passes the raw prompt to a model and grades its final response. Here the agent receives the same prompt in `instruction.md` plus a short footer asking it to write its final answer to `/workspace/answer.txt`; that file is graded with the official autorater prompt and metrics.

## What is DeepSearchQA?

DeepSearchQA evaluates deep research agents on difficult multi-step information-seeking tasks over the open web. Each prompt is a causal chain of lookups, and most answers are *sets* that must be found exhaustively, so the benchmark measures both comprehensiveness (recall) and precision (not hedging with extra candidates).

Scoring in the original benchmark: an LLM autorater (**Gemini 2.5 Flash**, zero-shot, with the prompt from the official Kaggle starter notebook) returns, for each gold item, whether the response contains it, plus a list of excessive answers. Per prompt:

- precision = found / (found + excessive), recall = found / |gold|, **F1** = harmonic mean (primary metric, averaged over prompts);
- outcome categories: **Fully Correct** (S = G), **Fully Incorrect** (S ∩ G = ∅), **Partially Correct**, **Correct with Extraneous Answers** (G ⊂ S).

## Adapter Features

- **Data loading:** downloads `DSQA-full.csv` from Hugging Face with the Python standard library (no third-party deps); `--source-csv` accepts a local copy. Honors `HF_TOKEN` if set.
- **Stable task IDs:** `deepsearchqa-000` … `deepsearchqa-899` from CSV row order; `task.toml` name is `google/deepsearchqa__<NNN>`.
- **Answer type is hidden** from the agent (as the dataset card requires); it is only in `tests/ground_truth.json`, which is not visible during the agent phase. It is not written to `task.toml` (keywords or metadata).
- **Official grader:** `tests/grade.py` embeds the official autorater prompt verbatim and computes per-prompt precision / recall / F1 and the four outcome categories.
- **Multi-metric reward:** `/logs/verifier/reward.json` contains `reward` (= F1), `f1`, `precision`, `recall`, `fully_correct`, `fully_incorrect`, `partially_correct`, `correct_with_extraneous`. Full judge output is saved to `/logs/verifier/grading_details.json`.
- **Judge backends (stdlib HTTP):** Gemini API by default (`GEMINI_API_KEY`, model `gemini-2.5-flash`). The judge model is `DSQA_JUDGE_MODEL` if set, else `JUDGE_MODEL`, else `gemini-2.5-flash`; the same order is used by `grade.py` standalone and by `parity/regrade_harbor.py`. Any OpenAI-compatible endpoint is used if the model is non-Gemini (`OPENAI_API_KEY`, optional `OPENAI_BASE_URL`). Lenient JSON parsing (code fences, trailing commas) and up to 4 retries with backoff.
- **Fail loudly on judge errors:** if the judge cannot be reached or returns unparseable output after retries, no reward file is written, so the trial shows as an error (resumable) rather than a silent 0.
- **Oracle without API cost (opt-in):** with `DSQA_EXACT_MATCH_SHORTCUT=1`, a response identical to the gold answer (ignoring only case and whitespace) is scored as fully correct without calling the judge. It is off by default, so every agent answer goes to the judge; turn it on only for oracle runs.
- **Parity split:** `--split parity` generates a deterministic subset (default 100 prompts, seed 42) stratified by `problem_category` × `answer_type`.
- **Internet access:** tasks use Harbor's default public network so agents can search and browse.

## Generated Task Structure

```
deepsearchqa/
├── deepsearchqa-000/
│   ├── task.toml                 # name, authors, keywords, timeouts, judge env
│   ├── instruction.md            # original prompt + answer-file footer
│   ├── environment/
│   │   └── Dockerfile            # python:3.12-slim + curl
│   ├── solution/
│   │   └── solve.sh              # oracle: writes the gold answer to /workspace/answer.txt
│   └── tests/
│       ├── test.sh               # runs grade.py
│       ├── grade.py              # official autorater prompt + P/R/F1
│       └── ground_truth.json     # problem, gold answer, answer_type, category
└── ...
```

Adapter code:

```
src/deepsearchqa/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_deepsearchqa.yaml
└── src/deepsearchqa/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/Dockerfile
        ├── solution/solve.sh
        └── tests/{test.sh, grade.py}
```

## Run Evaluation / Harness

### Running with the registry (after the dataset is published)

```bash
export GEMINI_API_KEY=...            # judge (not needed for the oracle)
DSQA_EXACT_MATCH_SHORTCUT=1 harbor run -d google/deepsearchqa   # oracle (no judge calls)
harbor run -d google/deepsearchqa -a <agent> -m "<model>"
harbor run -d google/deepsearchqa@parity -a <agent> -m "<model>"   # parity subset
```

### Using the job configuration

```bash
DSQA_EXACT_MATCH_SHORTCUT=1 harbor run -c src/deepsearchqa/run_deepsearchqa.yaml   # oracle
```

The config defaults to the oracle agent; uncomment an agent block to switch (and drop `DSQA_EXACT_MATCH_SHORTCUT=1` so answers are judged).

### Using a locally prepared dataset

```bash
DSQA_EXACT_MATCH_SHORTCUT=1 harbor run -p datasets/deepsearchqa   # oracle
harbor run -p datasets/deepsearchqa -a <agent> -m "<model>"
harbor job resume -p jobs/<job-dir>                        # resume (e.g. after judge errors)
```

### Running an individual trial

```bash
harbor trial start -p datasets/deepsearchqa/deepsearchqa-000
harbor trial start -p datasets/deepsearchqa/deepsearchqa-000 -a <agent> -m "<model>"
```

Use the mean of `reward` (F1) as the headline score; also report the mean of `fully_correct`, as the Kaggle leaderboard does.

## Usage: Create Task Directories

```bash
cd src/deepsearchqa
uv run deepsearchqa --output-dir ../../datasets/deepsearchqa
```

Flags:

- `--output-dir` — where tasks are written (default `datasets/deepsearchqa`)
- `--limit N` — first N tasks only
- `--overwrite` — replace existing task directories
- `--task-ids ...` — specific tasks (`deepsearchqa-007`, `007` or `7`)
- `--split {full,parity}` — all 900 prompts, or the stratified parity subset
- `--parity-size N`, `--parity-seed S` — parity subset size (default 100) and seed (default 42)
- `--source-csv PATH` — use a local `DSQA-full.csv` instead of downloading

## Comparison with Original Benchmark (Parity)

DeepSearchQA has no reference agent harness (the original grades a model's chat response), so parity follows Scenario 3: a custom agent, [FrontierAgent](https://github.com/ApodexAI/FrontierAgent)'s ReAct single agent (`stateful-react-agent`, commit `0991a7a9`), runs on both sides. It runs in FrontierAgent's own Docker image (`SANDBOX_BACKEND=container`), launched once per question by the same launcher ([`parity/frontier_launcher.py`](src/deepsearchqa/parity/frontier_launcher.py)). On the Harbor side it is wrapped as the `DeepSearchQAFrontierAgent` BaseAgent ([`parity/frontier_agent.py`](src/deepsearchqa/parity/frontier_agent.py)); on the original side it runs without Harbor. Both sides give the agent FrontierAgent's own prompt, `_render_instruction(problem)`; the Harbor wrapper strips the adapter's answer-file footer so the prompt is identical.

Parity subset: 100 prompts (`--split parity`, stratified by answer type, seed 42; 66 Set Answer, 34 Single Answer), 3 runs per side, both sides at the same time with 4 concurrent trials each. Scores are in percent, mean ± sample SEM.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| frontier-agent@0991a7a | deepseek-ai/deepseek-v4.1-flash-1017 | F1 | 3 | 100 (11.1%) | 93.87 ± 0.79 | 91.28 ± 0.40 |
| frontier-agent@0991a7a | deepseek-ai/deepseek-v4.1-flash-1017 | fully_correct_rate | 3 | 100 (11.1%) | 83.67 ± 0.88 | 79.67 ± 0.33 |
| frontier-agent@0991a7a, round 2 (recovery on) | deepseek-ai/deepseek-v4.1-flash-1017 | F1 | 3 | 100 (11.1%) | 91.61 ± 0.52 | 94.17 ± 0.59 |
| frontier-agent@0991a7a, round 2 (recovery on) | deepseek-ai/deepseek-v4.1-flash-1017 | fully_correct_rate | 3 | 100 (11.1%) | 78.67 ± 1.45 | 84.33 ± 0.88 |
| codex@0.172.0 | deepseek-ai/deepseek-v4.1-flash-1017 | F1 | 1 | 100 (11.1%) | — | 96.83 |
| codex@0.172.0 | deepseek-ai/deepseek-v4.1-flash-1017 | fully_correct_rate | 1 | 100 (11.1%) | — | 89.00 |

Per-run F1: original 95.33 / 93.67 / 92.61; Harbor 90.49 / 91.58 / 91.77. **The run ranges do not overlap** (gap of 0.84 points between the Harbor maximum and the original minimum). The paired per-prompt difference is −2.6 F1 points (bootstrap 95% CI −4.8 to −0.5), Averaging each prompt's F1 over its three runs, 21 prompts are lower on Harbor, 8 higher and 71 tied (raw counts, no threshold). What was checked:

- **Judge.** Grading the original run-1 answers with the adapter's `grade.py` gives 95.45 vs 95.28 from FrontierAgent's judge (98 of 99 identical), so the gap is not on the grading side.
- **Answer transfer.** The Harbor side's `answer.txt` equals the worker's final answer in 300 of 300 trials.
- **Agent behavior.** Reasoning-runaway frequency, tool calls per question and durations are similar on both sides, with no consistent direction across runs.
- **Malformed answers (not Harbor-specific).** 4 Harbor trials and 1 original trial ended with a non-answer, all scored 0. Both sides get the same `docker run` command (apart from the output directory) and byte-identical `question.txt` and agent instructions, so these come from FrontierAgent itself. There are two causes. (a) The 100-turn cap is reached mid-tool-use, so DSML tool-call markup becomes the answer (Harbor 347 and 408; the cap was reached in 50 Harbor vs 42 original trials). (b) A reasoning runaway persists after FrontierAgent's resamples, and the model replies with a one-line plan and no tool call (Harbor 267 in runs 1 and 2, original 267 in run 3; runaways occurred in 13 Harbor vs 12 original trials). An earlier version of this README reported 4 vs 0.

**Second round (recovery on).** The first-round rows above had recovery off. For the second round, 3 more runs per side were made with the same setup, launched together, with [final-answer recovery](#final-answer-recovery-shared-worker) on for both sides (`DSQA_FINAL_ANSWER_RECOVERY=1`, adapters `78a28e0`). Per-run F1: original 92.14 / 92.13 / 90.57; Harbor 95.34 / 93.75 / 93.41. The run ranges again do not overlap, but this time Harbor is higher: the paired per-prompt difference is +2.6 F1 points (bootstrap 95% CI 0.0 to 5.4), with 21 prompts higher on Harbor, 10 lower and 69 tied. Recovery changed no score in this round. It was applied on 2 Harbor and 4 original trials, and every recovered answer still scored F1 0 (5 of the 6 are prompt 267). One trial timed out (original run 3, prompt 347) and scores 0. No trial was excluded. Since the gap has a similar size and the opposite sign in the two rounds, it looks like variation between launches rather than an effect of the adapter. Pooled over both rounds (6 runs per side), F1 is 92.74 ± 0.66 original vs 92.72 ± 0.72 Harbor, with a paired difference of −0.02 (95% CI −1.6 to 1.6).

During run 3 the host went into low-power sleep for about 13.6 hours. Both sides were suspended together, and the agent's timer does not count the sleep. The 4 trials on each side that spanned it scored F1 0.92 (Harbor) and 0.38 (original), vs 0.93 and 0.53 on the same prompts in runs 1 and 2. As a sensitivity estimate, replacing the four original scores (mean 0.38) with their runs 1–2 mean (0.53) would raise original run 3 by about 0.6 F1 points. We don't know what those four trials would have scored without the interruption.

Judge: `zai-org/glm-5.3-flash` on both sides (temperature 1, `max_tokens` 32768, `reasoning_effort` max) with the official autorater prompt. Gemini 2.5 Flash, the official autorater, is not available to new API keys. Agent timeouts (3600 s) score 0 on both sides; no trial was excluded (300 of 300 scored per side). The codex row is a generalization check (Harbor only, built-in web search disabled since the model is not served by OpenAI; the agent searches with `curl`). 2 of 100 codex trials (255, 641) exited with a nonzero code when codex's context compaction called OpenAI's remote-compact endpoint, which the OpenAI-compatible gateway rejects. Trial 255 wrote no answer and scores 0; trial 641 had already written an answer, which was graded normally (F1 0.8). The reported 96.83 includes both.

Oracle: 900/900 tasks at `reward` = 1.0, 0 exceptions (`harbor run -c src/deepsearchqa/run_deepsearchqa.yaml`, harbor 0.25.0). The oracle run uses `DSQA_EXACT_MATCH_SHORTCUT=1`, so every oracle trial is graded via the exact-match shortcut and does not exercise the LLM autorater; the parity and codex runs had the shortcut off.

Links:
- Original benchmark: https://www.kaggle.com/benchmarks/google/dsqa/leaderboard
- Dataset: https://huggingface.co/datasets/google/deepsearchqa
- Parity agent: https://github.com/ApodexAI/FrontierAgent (commit `0991a7a9f8cb39ad43939aa6fa8a039226a04ef1`)
- Original-side parity runner: https://github.com/erinwang27y/FrontierAgent/tree/f9c1347a1d4c33eb84c9dcf057a966fb97e371c6/deepsearchqa_parity (commit `f9c1347`)
- Adapter PR: https://github.com/harbor-framework/adapters/pull/127
- Dataset PR: https://github.com/harbor-framework/harbor-datasets/pull/309
- Parity experiment artifacts: https://huggingface.co/datasets/erin0327/deepsearchqa-parity-experiments (`harborframework/parity-experiments` currently rejects uploads: it is over the Hub's 1,000,000-file limit)

### Reproduction

**Code versions used in the reported runs.**
- *Adapter (Harbor side, and the grader both sides share):* the run manifest (`original_parity/code_version.txt`) records adapters `931e0b8` plus uncommitted edits. A diff of those edits and a tarball of the adapter source were saved at run start. Every file in them is byte-identical to commit `e4fda28` (also to `71e8099` and `1b6d7a5`), so `e4fda28` is the tested adapter version. Later commits change the verifier defaults (exact-match shortcut off by default, judge-model precedence); with the parity settings below they grade the same way.
- *Original-side runner:* `erinwang27y/FrontierAgent@f9c1347` (`deepsearchqa_parity/run_original.py`). Compared with the snapshot saved when original run 1 started, it differs only in the docstring's usage example and an opt-in `--regrade` flag (off by default; the run path is unchanged). Original runs 2 and 3 ran this version; original run 1's agent phase ran the snapshot and was then re-graded with `--regrade` under the final judge settings. FrontierAgent itself is unmodified `0991a7a` (the Docker image).


Both sides need FrontierAgent's image built from commit `0991a7a9` (`docker build -t frontier-agent:0991a7a .` in the checkout) and a FrontierAgent `.env` with the agent model (`OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL`), the judge (`JUDGE_API_KEY`, `JUDGE_BASE_URL`, `JUDGE_MODEL`), `WEB_SEARCH_PROVIDER=parallel` with its key, and `DSQA_JUDGE_TEMPERATURE=1`, `DSQA_JUDGE_MAX_TOKENS=32768`, `DSQA_JUDGE_REASONING_EFFORT=max`.

The same `.env` also sets the final-answer recovery switch (see [Final-answer recovery](#final-answer-recovery-shared-worker)). It is passed to the worker container on both sides, so one line controls both:

```bash
# FrontierAgent .env
# Published 3+3 runs (first round): recovery off.
DSQA_FINAL_ANSWER_RECOVERY=0
# New runs (second round): recovery on, both sides.
DSQA_FINAL_ANSWER_RECOVERY=1
```

Use exactly one of the two value lines. The worker treats a missing line as `0`. Keep comments on their own lines: Docker's `--env-file` does not strip a trailing comment, so `DSQA_FINAL_ANSWER_RECOVERY=1   # ...` passes the whole string as the value and leaves recovery off.

Original side (run from a checkout of the [fork](https://github.com/erinwang27y/FrontierAgent/tree/f9c1347a1d4c33eb84c9dcf057a966fb97e371c6/deepsearchqa_parity) at commit `f9c1347`, with FrontierAgent's virtualenv):

```bash
export FRONTIER_AGENT_IMAGE=frontier-agent:0991a7a FRONTIER_AGENT_ENV_FILE=$PWD/.env
.venv/bin/python deepsearchqa_parity/run_original.py --adapter-dir /path/to/adapters/src/deepsearchqa \
    --out results/original-run1 --concurrency 4
```

Harbor side (from the adapters repo root):

```bash
cd src/deepsearchqa && uv run deepsearchqa --split parity --output-dir ../../datasets/deepsearchqa-parity && cd ../..
export PYTHONPATH=$PWD/src/deepsearchqa/src FRONTIER_AGENT_IMAGE=frontier-agent:0991a7a FRONTIER_AGENT_ENV_FILE=/path/to/FrontierAgent/.env
export DSQA_JUDGE_MODEL=openai/zai-org/glm-5.3-flash OPENAI_API_KEY=... OPENAI_BASE_URL=... DSQA_EXACT_MATCH_SHORTCUT=0 \
    DSQA_JUDGE_HTTP_TIMEOUT=600 DSQA_JUDGE_TEMPERATURE=1 DSQA_JUDGE_MAX_TOKENS=32768 DSQA_JUDGE_REASONING_EFFORT=max
harbor run -p datasets/deepsearchqa-parity -a deepsearchqa.parity.frontier_agent:DeepSearchQAFrontierAgent -n 4 -o jobs/parity-run1
```

Second round (recovery on): set `DSQA_FINAL_ANSWER_RECOVERY=1` in the `.env` and run the same two commands with new output directories. Each trial's `frontier_result.json` records the `recovery` decision, so which round a trial came from can be checked after the fact.

To re-grade a finished job's saved answers with the current judge settings: `python -m deepsearchqa.parity.regrade_harbor jobs/parity-run1/<timestamp>` (Harbor; works for any agent: it reads `agent/answer.txt` when the FrontierAgent wrapper wrote one, else the `response` saved in `verifier/grading_details.json`, and reports trials with neither as `missing_answer`) or `run_original.py ... --regrade` (original).

Codex generalization run: `harbor run -p datasets/deepsearchqa-parity -a codex -m openai/deepseek-ai/deepseek-v4.1-flash-1017 --ak web_search=disabled -n 8` with the same judge variables.

### Final-answer recovery (shared worker)

To remove those non-answers on both sides, the shared worker (`parity/frontier_worker.py`, run unchanged by both sides) has a final-answer recovery step (`parity/final_answer_recovery.py`). A final answer counts as a non-answer if it is empty, contains tool-call markup, or is a short reply that ends in a plan ("Let me verify ..."). For such answers, the worker sends exactly one extra request to the same agent model, with thinking off and tools disabled (`tool_choice: "none"`). There is no retry: the HTTP client's own retries are also disabled (`max_retries=0`). The request carries the agent's own conversation (system and task messages plus the most recent turns, up to about 150k characters) and asks for the final answer now. The recovered text is used only if it passes the same check. Otherwise, or if the request fails, the original answer is graded. The decision and the single request's outcome are recorded under `recovery` in each trial's `frontier_result.json`. Agent timeouts are unaffected, because the worker is stopped before it gets there.

Checked against the saved answers of the first 3+3 runs, the check flags exactly the 5 non-answers above and no real answer. A live recovery on the 4 Harbor non-answers produced a full answer each time (3–6 s, one request each). This step changes FrontierAgent's stock behavior and was not used in the first runs. It is off unless `DSQA_FINAL_ANSWER_RECOVERY=1` is set in FrontierAgent's `.env` (see Reproduction).

## Notes & Caveats

- **Output file instead of chat response.** The original harness grades a model's final chat response. CLI agents in Harbor do not return a single response, so the instruction adds a footer asking for the final answer in `/workspace/answer.txt` and noting that missing and extra items both lower the score. The prompt itself is unchanged. For the FrontierAgent parity runs, the wrapper strips this footer so both sides give the agent the same prompt (see Parity).
- **Answer type hidden.** As required by the dataset card, `answer_type` is never shown to the agent; it is passed only to the autorater.
- **Single-answer hedging.** The paper says that for Single Answer prompts, returning several candidates counts as a failure. The official autorater prompt and F1 formula (which this adapter reproduces) give partial F1 in that case (e.g. 1 correct + 1 extra → F1 0.667); `correct_with_extraneous` flags these cases, and `fully_correct` treats them as failures.
- **Empty answers** (no file or empty file) score 0 on all metrics and count as `fully_incorrect`. Some third-party harnesses exclude empty responses from the F1 mean instead.
- **Judge model matters.** The dataset card warns that a different autorater or prompt can change results significantly. Use `gemini-2.5-flash` for comparability; other models (via `DSQA_JUDGE_MODEL`) are for convenience only.
- **Exact-match shortcut (oracle only).** Off by default. With `DSQA_EXACT_MATCH_SHORTCUT=1`, responses equal to the gold answer up to case and whitespace skip the judge and get F1 = 1. Punctuation is not normalized away, so `-5` never matches `5` (nor `1,000` `1000`); such answers always go to the judge. `tests/test_grade.py` covers these cases.
- **Judge verdict parsing.** Correctness values should be JSON booleans. A quoted `"false"` (or `"no"`, `"0"`) counts as not found here; FrontierAgent's judge applies `bool()` and would count it as found. In the parity runs all 1,027 correctness values from the judge were booleans, so this did not affect the results. Covered by `tests/test_grade.py`.
- **Web drift.** Answers reflect the web when the benchmark was built; later web changes can make some answers stale for live-search agents. This is inherent to the original benchmark.
- **Timeouts.** Agent timeout is 3600 s per task. Verifier timeout is 3000 s, enough for 4 judge attempts even when the per-request judge timeout (`DSQA_JUDGE_HTTP_TIMEOUT`, default 180 s) is raised to 600 s for a slow judge endpoint.

## Tests

```bash
cd src/deepsearchqa && uv run --with pytest pytest tests
```

Unit tests (no network, stubbed judge) for the grader (exact-match shortcut default and its sign/punctuation controls, verdict parsing, judge-model precedence, metrics), task generation (`answer_type` not in agent-visible files) and `parity/regrade_harbor.py` (answer source fallback, missing answers).

## Installation / Prerequisites

- Docker installed and running
- Harbor CLI: `uv tool install harbor`
- `uv` for the adapter package (no third-party dependencies): `cd src/deepsearchqa && uv sync`
- Network access to `huggingface.co` to download `DSQA-full.csv` (or pass `--source-csv`)
- API keys:
  - `GEMINI_API_KEY` — autorater (default `gemini-2.5-flash`); not needed for the oracle
  - optional `DSQA_JUDGE_MODEL` + `OPENAI_API_KEY` (+ `OPENAI_BASE_URL`) for an OpenAI-compatible judge
  - the agent's own model key(s)

## Troubleshooting

- **Trials error with "judge failed, no reward written"**: `GEMINI_API_KEY` is missing or the judge API failed. Check `/logs/verifier/grading_details.json` in the trial directory, fix the key, then `harbor job resume -p jobs/<job-dir>`.
- **Download fails (HTTP 401/403)**: set `HF_TOKEN`, or download `DSQA-full.csv` manually and use `--source-csv`.
- **Tasks are skipped**: existing task directories are kept unless `--overwrite` is passed.
- **Using a different judge**: `export DSQA_JUDGE_MODEL=gpt-5-mini OPENAI_API_KEY=...` (any non-Gemini model name routes to the OpenAI-compatible client).

## Citation

```bibtex
@misc{gupta2026deepsearchqa,
  title={DeepSearchQA: Bridging the Comprehensiveness Gap for Deep Research Agents},
  author={Nikita Gupta and Riju Chatterjee and Lukas Haas and Connie Tao and Andrew Wang and Chang Liu and Hidekazu Oiwa and Elena Gribovskaya and Jan Ackermann and John Blitzer and Sasha Goldshtein and Dipanjan Das},
  year={2026},
  eprint={2601.20975},
  archivePrefix={arXiv},
  primaryClass={cs.CL},
  url={https://arxiv.org/abs/2601.20975},
}
```

## Authors & Contributions

This adapter is developed and maintained by [Erin Wang](mailto:erinwang27y@gmail.com).

**Issues and Contributions:**
- Submit issues and pull requests to the [harbor-framework/adapters](https://github.com/harbor-framework/adapters) repository.
