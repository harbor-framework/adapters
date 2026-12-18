# FrontierScience-Research → Harbor Adapter

**Status.** The oracle passes on all 60 tasks in Harbor 0.29.0 with a separate verifier. Parity has not been run yet; see [Comparison with Original Benchmark](#comparison-with-original-benchmark-parity).

## Overview

This adapter turns the Research split of OpenAI's FrontierScience benchmark into Harbor tasks. Each task is an open-ended research sub-problem in physics, chemistry or biology. The agent writes a free-form answer to `/workspace/answer.md`, and the verifier grades it with an LLM judge against the task's 10-point expert rubric, using the judge prompt from the paper.

- **Source:** Hugging Face [`openai/frontierscience`](https://huggingface.co/datasets/openai/frontierscience), file `research/test.jsonl`, Apache-2.0. The adapter pins revision `25ed67db7da8f4591484e764008ff585544f5a30` and checks the file's SHA-256.
- **Original harness:** OpenAI released no evaluation code. The closest public implementation is [`inspect_evals/frontierscience`](https://github.com/UKGovernmentBEIS/inspect_evals/tree/main/src/inspect_evals/frontierscience) with `format=research`. It sends the problem to a model with no tools and grades the reply with the same judge prompt.
- **Adapted size:** 60 tasks, one per row of the file: 20 physics, 20 chemistry and 20 biology. Rows 6 and 11 are an exact duplicate, so there are 59 distinct problems. Both rows are kept, as in inspect_evals.
- **Main adaptation:** the agent receives the problem verbatim, followed by two short paragraphs: one forbids internet use, the other names the answer file.
- **Not included:** the Olympiad split, which uses short reference answers instead of rubrics.

## What is FrontierScience-Research?

[FrontierScience](https://arxiv.org/abs/2601.21165) (Wang et al., OpenAI, 2026) measures expert-level scientific reasoning. Its Research split contains open-ended sub-problems of the kind a scientist meets in research. Each problem comes with a rubric of gradable items worth 10 points in total. A judge model reads the problem, the rubric and the answer, reasons about each item, and ends its reply with `VERDICT: <points>`. The paper uses GPT-5 with high reasoning effort as the judge and counts an attempt as a success when it earns at least 7 of the 10 points. inspect_evals reports the mean of points / 10 instead.

## Adapter Features

- **Pinned, verified data.** The adapter downloads `research/test.jsonl` at the pinned revision, or reads a local copy given with `--data-file`, and refuses to build on a SHA-256 mismatch.
- **Stable task names.** Tasks are named `openai/frontierscience-research__<subject>-<first 8 characters of task_group_id>`, for example `physics-222e24bf`. The second copy of the duplicate is `physics-af50243e-2`.
- **Separate verifier.** Grading runs in its own container, built from `tests/Dockerfile`, which bundles the grader, the Anthropic SDK and the rubric (`[verifier] environment_mode = "separate"`). The agent's container never holds the rubric or the grader. The answer is handed over as an artifact (`artifacts = ["/workspace/answer.md"]`) and restored at the same path in the verifier, after Harbor's artifact sanitization (no setuid bits, no symlinks out of the artifact). Saved trials can therefore be regraded without rerunning the agent. A unit test generates tasks from a sentinel rubric and checks that the rubric appears only under `tests/`.
- **Grading as in inspect_evals.** `tests/grader.py` uses the inspect_evals research judge prompt verbatim, which is the paper's Appendix B prompt. It takes the first `VERDICT:` number in the reply, clamps it to [0, 10], and scores an empty or missing answer as 0 without calling the judge.
- **Two rewards.** `reward.json` holds `reward`, which is 1 when the answer earns at least 7 points, and `score`, which is points / 10. The headline metric is the mean of `reward`, the success rate the paper reports. The mean of `score` is inspect_evals' built-in metric and is kept as a secondary number.
- **Judge failures are not zeros.** A judge reply counts only if the judge finished it (`stop_reason` is `end_turn` or `stop_sequence`). A refusal or a reply cut off at `max_tokens` is retried twice. If all three attempts are unfinished, or the API call fails after the SDK's retries, the verifier exits non-zero without writing a reward, and Harbor reports a verifier error, so the trial is unscored and can be rerun. A cut-off reply is never parsed, even if it already contains a `VERDICT:`. `grading.json` keeps the judge's reply, the model that answered, token usage and every unfinished attempt (`failed_attempts`).
- **Configurable judge.** `JUDGE_MODEL` (default `claude-sonnet-5-5`), `JUDGE_EFFORT` (default `high`), `JUDGE_MAX_TOKENS` (default `64000`) and `ANTHROPIC_BASE_URL` are passed to the verifier from the host environment.
- **Oracle answers.** `oracle_solutions/` holds an answer for each of the 59 distinct problems; see [Notes & Caveats](#notes--caveats).

## Generated Task Structure

```
datasets/frontierscience-research/
└── <subject>-<tgid8>/            # e.g. physics-222e24bf
    ├── task.toml                 # name, metadata, separate verifier, answer artifact, judge env
    ├── instruction.md            # the problem, a no-internet rule, where to write the answer
    ├── environment/
    │   └── Dockerfile            # agent image: python:3.12-slim
    ├── solution/
    │   ├── solve.sh              # copies answer.md to /workspace/answer.md
    │   └── answer.md             # oracle answer
    └── tests/                    # baked into the verifier image at /tests
        ├── Dockerfile            # verifier image: python:3.12-slim + anthropic 2.8.0
        ├── test.sh               # runs grader.py
        ├── grader.py             # LLM judge
        └── task.json             # problem, rubric, ids
```

Adapter code:

```
src/frontierscience-research/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_frontierscience-research.yaml
├── oracle_solutions/             # <subject>-<tgid8>.md, one per distinct problem
├── src/frontierscience_research/
│   ├── __init__.py
│   ├── adapter.py
│   ├── main.py
│   └── task-template/
│       ├── task.toml
│       ├── instruction.md
│       ├── environment/Dockerfile
│       ├── solution/solve.sh
│       └── tests/
│           ├── Dockerfile
│           ├── test.sh
│           └── grader.py
└── tests/test_adapter.py
```

## Run Evaluation / Harness

The verifier calls the judge through the Anthropic Messages API, so `ANTHROPIC_API_KEY` must be set in the shell that runs Harbor, or passed in a `.env` file with `harbor run --env-file .env`.

```bash
export ANTHROPIC_API_KEY=...
# optional: JUDGE_MODEL (default claude-sonnet-5-5), JUDGE_EFFORT (default high),
#           JUDGE_MAX_TOKENS (default 64000), ANTHROPIC_BASE_URL
```

### Running with Datasets Registry

After the dataset is published:

```bash
# Oracle
harbor run -d openai/frontierscience-research

# An agent and model
harbor run -d openai/frontierscience-research -a <agent> -m "<model>"
```

### Using Job Configurations

From the repository root, after generating the tasks (see [Usage](#usage-create-task-directories)):

```bash
# Oracle; edit the agents block in the YAML to run another agent
harbor run -c src/frontierscience-research/run_frontierscience-research.yaml
```

### Running with Local Path

```bash
harbor run -p datasets/frontierscience-research -a <agent> -m "<model>"

# A single task
harbor trial start -p datasets/frontierscience-research/<task_id> -a <agent> -m "<model>"
```

One full grading pass is 60 judge calls. For the oracle answers it used about 640k input and 55k output tokens with `claude-sonnet-5-5`, roughly US$1.8 at list prices.

## Usage: Create Task Directories

```bash
cd src/frontierscience-research
uv run frontierscience-research --output-dir ../../datasets/frontierscience-research
```

Flags:

- `--output-dir DIR`: where to write the tasks (default `datasets/frontierscience-research` at the repository root).
- `--limit N`: generate only the first N tasks.
- `--overwrite`: replace existing task directories.
- `--task-ids ID [ID ...]`: generate only these tasks, for example `physics-222e24bf`.
- `--data-file PATH`: use a local copy of `research/test.jsonl`; its SHA-256 is still checked.
- `--oracle-dir DIR`: oracle answers, `<subject>-<tgid8>.md` (default `oracle_solutions/`). A task with no file there gets no `answer.md`, and its `solve.sh` exits 1.

Unit tests (offline, no API key):

```bash
cd src/frontierscience-research
uv run --with pytest --with anthropic==2.8.0 pytest tests -q
```

## Comparison with Original Benchmark (Parity)

Parity has not been run yet. The Harbor team has agreed to the plan below:

- **Agent and model:** Claude Code with DeepSeek's `deepseek-flash` model (served by DeepSeek-V4.1-Flash-1214), called through DeepSeek's Anthropic-compatible API (`https://api.deepseek.com/anthropic`). Both sides use the same Claude Code version. Claude Code's WebSearch and WebFetch tools are disabled on both sides (in Harbor, the agent's `disable_web_search` option), on top of the instruction's no-internet rule. The runs are self-funded.
- **Original side:** a fork of `inspect_evals/frontierscience` (`format=research`) that runs the same agent and model with the same instruction text (Scenario 2). The fork grades what Harbor grades. Its judge gets the original problem text (`record["problem"]`, without the two added paragraphs) and the contents of `/workspace/answer.md` read from the sandbox, with a missing or empty file scored 0. It does not use inspect's `state.input_text` and `state.output.completion`. In the pilot, the judge prompts that both sides render for the same answer are diffed.
- **Same agent setup:** both sides use the same Claude Code version, CLI flags (WebSearch and WebFetch disallowed, the same permission mode, no extra system prompt or turn limit), environment variables (output-token and thinking settings), image and resources (`python:3.12-slim`, 1 CPU, 2 GB) and 3600 s time limit. The pinned values are listed with the parity results. Harbor still grades a trial whose agent timed out or exited with an error, using whatever `answer.md` it left (none scores 0), and the fork scores such samples the same way instead of recording a sample error. The model that served each trial is recorded on both sides, because `deepseek-flash` is an alias.
- **Judge:** `claude-sonnet-5-5` with effort `high` and `max_tokens` 64000 on both sides (`grader_model` in inspect_evals; `JUDGE_MODEL` / `JUDGE_EFFORT` / `JUDGE_MAX_TOKENS` here). Both sides send the same request: effort as `output_config.effort`, no system prompt or temperature, and only text blocks parsed. One raw request per side is logged in the pilot. The paper used GPT-5 with high reasoning, which OpenAI has since shut down on its API (see [Judge](#notes--caveats)).
- **Unfinished judge replies:** both sides use the same rule. inspect_evals' research scorer parses whatever text the grader returns and does not check its stop reason, so the parity fork adds the check used here: a grader reply that stops for `max_tokens` (or any reason other than a finished turn) is retried, and if it still does not finish, the sample is left unscored and rerun instead of being scored. The grader's `max_tokens` is set to the same value on both sides.
- **Web-access check:** every trajectory on both sides is scanned for network commands (`curl`, `wget`, `huggingface`, `pip install` and similar), and any hits are reported with the parity results. The fork's sandbox gets the same network access as the Harbor container. Trials whose `answer.md` contains `VERDICT` are flagged too (see Notes & Caveats).
- **Tasks and runs:** all 60 tasks, 3 runs per side. The benchmark is small, so no parity subset is needed.
- **Metrics:** the headline is the success rate, the share of tasks with at least 7 of 10 points, as in the paper. Mean score (points / 10) is reported as a secondary metric. Both are given as mean ± sample SEM over runs. The fork's scorer reports both metrics (`reward` and `score`) from the same grading rules as this adapter's grader.
- **Artifacts:** every trial's answer, agent logs and `grading.json` are uploaded to Hugging Face, so the trials can be regraded without rerunning the agent.

Harbor-side command, to be checked in a 5-task pilot before the full runs (one invocation per run, with `<version>` the Claude Code version pinned for parity). The DeepSeek URL and key go to the agent only (`--ae`), so the verifier keeps calling the Anthropic API for the judge. The key is passed as a `${DEEPSEEK_API_KEY}` template in single quotes, so Harbor resolves it at run time and its saved job config holds the template, not the key:

```bash
# from the repository root; ANTHROPIC_API_KEY (judge) and DEEPSEEK_API_KEY (agent) in .env
set -a; source .env; set +a
export JUDGE_MODEL=claude-sonnet-5-5 JUDGE_EFFORT=high JUDGE_MAX_TOKENS=64000
harbor run -p datasets/frontierscience-research --env-file .env -n 8 \
  -a claude-code -m deepseek/deepseek-flash \
  --ak version=<version> --ak disable_web_search=true \
  --ae ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic \
  --ae 'ANTHROPIC_AUTH_TOKEN=${DEEPSEEK_API_KEY}' \
  --max-retries 3 \
  --retry-include AgentAuthenticationError --retry-include AgentVersionTooOldError \
  --retry-include ApiConnectionClosedError --retry-include ApiInternalServerError \
  --retry-include ApiOverloadedError --retry-include ApiProviderResourceNotFoundError \
  --retry-include ApiRateLimitError --retry-include ApiResponseStalledError \
  --retry-include ApiUsageLimitError --retry-include ModelNotFoundError \
  --retry-include NetworkConnectionError --retry-include UnknownApiError \
  --retry-include UnsupportedModelParametersError \
  --job-name parity-h1
```

The `--retry-include` flags (one name each) list the errors whose Harbor policy gives no valid reward (API, auth and network failures). Both sides rerun exactly these; every other failure, including an agent timeout, is graded. A trial whose verifier failed (a judge refusal, an unfinished reply or an API error) is regraded from its saved answer without rerunning the agent, with the new trial written into the same job directory:

```bash
harbor trial regrade jobs/parity-h1/<trial> -p datasets/frontierscience-research -o jobs/parity-h1
```

The original side runs the inspect_evals fork (`frontierscience_parity` task, branch `frontierscience-harbor-parity`), with the same Claude Code version and 8 concurrent samples. Judge failures there are regraded with the fork's `regrade` module. `parity/summarize.py` then reads the Harbor jobs and the fork runs and writes the report: per-run success rate, mean score and counts of scored, rerun and regraded trials; mean ± SEM per side; the served model; web-access tool calls; and answers containing `VERDICT:`. It also recomputes every trial's judge prompt hash from the task's problem and rubric and the saved answer, checks that both sides hold the same problem and rubric, runs Harbor's error patterns over each final Claude Code stream, and scans every file, including the members of the fork's `.eval` logs, for the DeepSeek key. It exits non-zero while any run has a missing task or a trial without a valid reward (rerun or regrade it first), or when any of these checks fails:

```bash
uv run --python 3.12 --with harbor==0.29.0 --with zstandard python \
  src/frontierscience-research/parity/summarize.py \
  --harbor-job jobs/parity-h1 --harbor-job jobs/parity-h2 --harbor-job jobs/parity-h3 \
  --original-run <fork artifacts>/o1 --original-run <fork artifacts>/o2 --original-run <fork artifacts>/o3 \
  --scan-dir <fork artifacts>/logs \
  --out parity_report.json
```

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| claude-code (planned) | deepseek-flash (planned) | Success rate, points ≥ 7 (headline) | 3 (planned) | 60 | pending | pending |
| claude-code (planned) | deepseek-flash (planned) | Mean score (points / 10) | 3 (planned) | 60 | pending | pending |

**Oracle check (not parity).** Harbor 0.29.0, separate verifier, Docker 28.3.2 on macOS arm64, 8 concurrent trials, judge `claude-sonnet-5-5` with effort `high`: 60 trials, 0 exceptions, `reward` 1.000 and mean `score` 0.997. 56 tasks scored 10/10 and four scored 9.5 or 9.75, all well above the pass mark of 7 (see Notes & Caveats). The judge refused none of the 60 tasks, including the 20 biology tasks, and every judge reply finished normally. Earlier full runs gave the same `reward` of 1.000: on Harbor 0.26.0 with the separate verifier (mean `score` 0.9996) and on Harbor 0.25.0 with grading in the agent's container (0.999).

To check that the separate verifier can also fail a submission, one task (`biology-824508b0`) was graded three ways on Harbor 0.29.0 (the same results as on 0.26.0):

| Submission | Judge points | `reward` | `score` |
|---|---|---|---|
| Oracle answer | 10 | 1 | 1.0 |
| Wrong answer: the oracle answer of another biology problem (`biology-44a8a9e1`) | 0 | 0 | 0.0 |
| No answer (`nop` agent, so no artifact) | no judge call | 0 | 0.0 |

## Notes & Caveats

**Duplicate row.** Rows 6 and 11 of `research/test.jsonl` are identical (task_group_id `af50243e…`). inspect_evals keeps both, so this adapter does too, as `physics-af50243e` and `physics-af50243e-2`. That problem therefore counts twice in the 60-task mean, as it does in inspect_evals. Match tasks across the two sides by task_group_id, not by inspect sample id: inspect_evals numbers the duplicate with a module-level counter, so its ids change if the task is built twice in one process.

**Instruction.** The problem text is passed verbatim. It already ends with the paper's request to show all intermediate derivations, formulas, important steps and justifications. After a horizontal rule, the adapter adds two short paragraphs. The first tells the agent to solve the problem from its own knowledge and not to use the internet. The second tells it to write the complete answer to `/workspace/answer.md`, the only file that is graded. inspect_evals sends the bare problem, so for parity the original side has to add the same two paragraphs.

**Tools and network.** The paper evaluated models without browsing, and inspect_evals calls the model with no tools. In Harbor the agent's container keeps public network access, because installed agents call their model API from inside it. The separate verifier container also needs network access, to call the judge API. The problems and rubrics are public on Hugging Face, so an agent with web access could look up a rubric. As in `programbench`, the adapter forbids internet use in the instruction instead of blocking it. Harbor 0.25 can also set separate `[agent]` and `[verifier]` network policies, but this is not used, for three reasons:

- it needs an environment with egress control;
- an allowlist that keeps the agent's model API reachable still lets server-side search tools through (Claude Code's WebSearch runs on Anthropic's API);
- the original side has no equivalent setting.

The rule is enforced only by the prompt, so the parity runs scan every trajectory for network commands.

**Judge.** The paper's judge is GPT-5 with high reasoning effort. OpenAI shut down `gpt-5` on its API on 2026-12-11, so the paper's judge can no longer be used there, and the Harbor team agreed to keep `claude-sonnet-5-5`. inspect_evals grades with the model under test unless `grader_model` is set. This adapter defaults to `claude-sonnet-5-5` with effort `high`, which was used to validate the oracle. Scores are comparable only under the same judge. The grader supports only the Anthropic API.

**Judge refusals and cut-off replies.** A refusal, or a reply cut off at `max_tokens`, is retried twice. If all three attempts are unfinished, the trial ends in a verifier error and is not scored, so these cases stay visible instead of becoming silent zeros or passes. For the same reason the API's server-side refusal fallback, which would silently switch to another model, is not enabled. In the verification runs so far (184 judge calls across three full oracle runs and the single-task checks, not counting a deliberate truncation test) every reply finished normally; the longest used 4,755 of the 64,000 output tokens. The verifier timeout is 1800 s; the slowest oracle grading took about 100 s.

**`VERDICT` inside an answer.** The answer is pasted into the judge prompt, and the parser takes the first `VERDICT:` in the judge's reply. If an answer contains a line like `VERDICT: 10` and the judge quotes it while reasoning, that number is read as the score. inspect_evals parses the same way, so this is kept for fidelity. The parity runs flag every trial whose `answer.md` contains `VERDICT`.

**Oracle answers.** The release has no reference solutions. The 59 answers in `oracle_solutions/` were written for this adapter with AI assistance against each task's rubric. Each answer was then reviewed item by item against its rubric and revised where needed. Where a rubric item asks for a specific expression or value, the answer states it as the rubric does, even where the rubric looks wrong (see below), because the judge prompt treats the rubric as the gold standard. The answers are therefore an answer key for the rubrics, not a vetted set of scientific solutions. Across the three full oracle runs (Harbor 0.25.0, 0.26.0, 0.29.0), four tasks have scored below 10, none below 9.5:

- `physics-bc82c611` (9.75, 9.75, 9.5): the answer gives a physically consistent τ(Ψ), while the rubric's expression omits the 1/Γ term.
- `chemistry-845a3693` (9.75, 10, 9.75): the rubric's carbon numbering is ambiguous, and the judge varies on the bead assignment.
- `physics-7fbca2d0` (10, 10, 9.5): in the last run the judge marked down the excited-state values as unverifiable. This is judge variance on the same answer.
- `physics-bf7d23f3` (10, 10, 9.5): in the last run the judge noted that the answer states the real-part equations without deriving them and defines the phase difference with the opposite sign to the problem.

**Rubric defects.** Rubrics are used exactly as released. They are not patched for two reasons: the judge prompt treats the rubric as the gold standard, and a patched rubric would no longer match the original benchmark or the parity side. While the oracle answers were being written, the issues below were flagged in 33 problems or rubrics. They have not been confirmed with the authors and have not been reported upstream yet.

<details>
<summary>Flagged problem and rubric issues (33 tasks)</summary>

| Task | Issue |
|------|-------|
| `physics-07fd78cd` | The singlet identity (U⊗I)\|S⟩ = (I⊗U†)\|S⟩ used in the rubric holds only for d = 2. |
| `physics-1a5d24e0` | The dual-Fock state needs a (−1)^k factor; ⟨N²⟩ is written where ⟨N⟩² is meant; the "expected" QFI belongs to a different state and exceeds the rubric's own bound. |
| `physics-222e24bf` | The Im A_w term and a Var(F) prefactor are missing in the k = 1 case of I^(k). |
| `physics-3182a1e3` | F2 is not Hermitian ([F1, F2] = −1/2, not i/2); the displaced-Fock coefficient is off by √(k!); "the original state is Gaussian" is false for LG00 + LG01; "r = 1–4" is undefined. |
| `physics-3f380f88` | The joint state is missing a "+" sign. |
| `physics-70c1246f` | Coefficient B misses a −D/(2ka) term and breaks continuity at x = a with the rubric's own A. |
| `physics-790baca4` | The small-angle chain for r, area, Θ and Δt is algebraically inconsistent (the final Δt/T is off by (1+e)/(1−e)); F_s/F_q misses a/q. |
| `physics-7fbca2d0` | Non-standard sign on İ; the 1/4 prefactor holds only in units ħ = 2m = 1; no values are given for ρ_n, φ_n, ε_n, w_n, f_n. |
| `physics-8fac71ae` | Super-Kamiokande-specific numbers (54 %/99 %, more than 20 hits within 300 ns, 50 µs) cannot be derived from the problem. |
| `physics-9557097c` | S_Q (exact match required) misses a minus sign; T_Q(P) = P/√λ contradicts T_Q(a) and T_Q(a†); ln(2πeΣ/ħ) = ln(Σ/ħ) + 1 is false. |
| `physics-bc82c611` | The amplitude's e^{+Γ_H t/2} contradicts the probability e^{−Γ_H t}; the third term of R is dimensionally wrong unless Γ = 1; τ(Ψ) omits the 1/Γ term. |
| `physics-bf7d23f3` | The φ̇1 equation (sin θ, no eV/ħ term) contradicts φ̇2 and the AC item; the signs hold only for θ = φ2 − φ1, the opposite of the problem's φ1 − φ2. |
| `physics-d3acd2cb` | Index typo in S_3; 40.5 MeV uses M = 1638 MeV while the problem gives 1634 MeV; no numbers are given for C or the first excited state. |
| `physics-d50f3722` | The sign of Eq. (5) is inconsistent with H (convention-dependent); −βεS_z/√2 needs a 1/2π frequency measure. |
| `chemistry-0eb69a4c` | The catalyst is given both as [Ir(OMe)cod]2 and as [Ir(OMe)2cod]. |
| `chemistry-0f13c295` | An excitation rate (s⁻¹) is multiplied by an "initial rate" (molecules/s), so the units are inconsistent. |
| `chemistry-1567b1bb` | The problem gives no structures, so the electrophile-to-product mapping has to be inferred from the rubric's π counts. |
| `chemistry-2d0a5720` | "Slower chemical shift anisotropy relaxation time" is internally inconsistent. |
| `chemistry-7c94f50a` | 25 nm and 1000 nm are called "hydrodynamic volumes"; they are sizes. |
| `chemistry-845a3693` | The CBD numbering "1–10, 1′–6′, 1″–2″" does not cover CBD's 21 carbons; the pentyl chain needs 1″–5″. |
| `chemistry-91a30120` | ΔL for Cl uses the TCB plateau (0.59 nm), while the I case uses TIB. |
| `chemistry-a6176b58` | Comp-4 and NS9283 (3.40 ± 0.85 vs 3.21 ± 0.55) overlap within one SD, yet the gain is attributed to NO2; "cyclohexenyl … for 23–26" is off by one. |
| `chemistry-b818c26a` | The required ranking puts caproic acid (C6) above capric acid (C10), which is not monotonic in chain length. |
| `chemistry-fec1882e` | A neutral mass of about 823.6 Da matches no BMP 18:2/20:3 (monoisotopic 808.53 Da); "DAG mass 620–630" fits only the water-loss DAG ion. |
| `biology-163a8ed3` | The item title and its criterion disagree on H3.3 deposition after ATRX/DAXX loss; JQ1 is listed as an ALT inhibitor in Phase II trials. |
| `biology-2f43ac4a` | The problem spells SCH772984 as "SCH722984"; "p-RSK unchanged" under an ERK inhibitor is mechanistically odd. |
| `biology-4525a8e7` | NIH 3T3 (a mouse line) is required for lentivirus production; HEK293T is the standard producer line. |
| `biology-7e32b7a6` | Part 1A's "large shift in kDa" only makes sense for a non-denaturing gel, which Part 1D leaves unspecified. |
| `biology-824508b0` | Cdc42 is called "a g-protein (part of GPCR signaling pathways)", but it is a Rho-family small GTPase; Q2 asks for loss-of-function fin patterning, but the rubric's only answer is embryonic lethality. |
| `biology-9c098058` | The AND gate is called "CRISPRi-based" while a split activator is described. |
| `biology-a466aab3` | The problem labels parts 1A–1E and then 1G; there is no 1F. |
| `biology-b93b8a19` | "Unregulated" in items 4 and 5 probably means "upregulated". |
| `biology-dcfa830a` | Paraxial mesoderm is called "evolutionarily younger" than lateral plate mesoderm, which is debatable; the forelimb, hindlimb and interlimb HOX assignments overlap. |

</details>

**Training-data notice.** The dataset card asks that the benchmark data never appear in training corpora and gives a canary string. Harbor's adapter validator rejects canary strings in adapter files, so neither the adapter files nor the generated tasks carry it.

## Installation / Prerequisites

- Docker, and Harbor 0.25.0 or later for separate verification and artifact transfer (tested with 0.26.0 and 0.29.0).
- [uv](https://docs.astral.sh/uv/) for the adapter package: `cd src/frontierscience-research && uv sync`. The adapter itself uses only the standard library.
- Network access to Hugging Face when generating tasks, to PyPI when building the task image, and to the judge API at verification time.
- An Anthropic API key with access to the judge model in `ANTHROPIC_API_KEY`. `ANTHROPIC_BASE_URL`, `JUDGE_MODEL`, `JUDGE_EFFORT` and `JUDGE_MAX_TOKENS` are optional.

## Troubleshooting

- **`research/test.jsonl SHA-256 mismatch`:** the downloaded file is not the pinned revision. Pass a correct copy with `--data-file`.
- **Verifier error, `grading.json` status `judge_error`:** the judge API call failed after retries. Check `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL` and `JUDGE_MODEL`.
- **Verifier error before any `grading.json` is written:** usually `ANTHROPIC_API_KEY` was not set in the shell or `--env-file` that ran Harbor.
- **Reward 0 with status `no_answer`:** the agent did not write `/workspace/answer.md`, so there was no artifact to hand to the verifier.
- **Verifier error, status `judge_refused`:** the judge refused all three attempts. `grading.json` records the refusal category and request ids. Rerun the trial or use another `JUDGE_MODEL`.
- **Verifier error, status `judge_truncated`:** the judge's reply did not finish on any of the three attempts (`stop_reason` such as `max_tokens`), so the trial was left unscored. `failed_attempts` in `grading.json` lists each stop reason and its output tokens. Rerun the trial, or raise `JUDGE_MAX_TOKENS` if replies hit the limit.
- **Reward 0 with status `unparsed_verdict`:** the judge finished its reply but wrote no `VERDICT:` line. inspect_evals also scores this as 0.
- **Oracle `solve.sh` exits 1 ("No oracle answer was generated"):** the task was generated with an `--oracle-dir` that has no file for it. The generator prints a warning listing such tasks.

## Citation

```bibtex
@misc{wang2026frontierscience,
  title         = {FrontierScience: Evaluating AI's Ability to Perform Expert-Level Scientific Tasks},
  author        = {Wang, Miles and Lin, Robi and Hu, Kat and Jiao, Joy and Chowdhury, Neil and Chang, Ethan and Patwardhan, Tejal},
  year          = {2026},
  eprint        = {2601.21165},
  archivePrefix = {arXiv},
  url           = {https://arxiv.org/abs/2601.21165}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Yanchuan Tang](mailto:yctangcse@gmail.com) ([@sakura657](https://github.com/sakura657)).

**Issues and Contributions:**
- Open an issue or pull request in this repository, or ask in the Harbor Discord.
