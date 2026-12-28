# Chess Puzzles → Harbor Adapter

## Overview

The adapter converts all 100 Epoch AI Chess Puzzles to Harbor tasks with separate
grading. The paired comparison uses the upstream `qa_agent` on ten predeclared
positions. Separate [standard agent runs](#standard-agent-check-on-harbor) test
the CLI answer-file path. Both datasets are awaiting registry publication.

Source: [epoch-research/chess-puzzles-mirror](https://github.com/epoch-research/chess-puzzles-mirror/tree/2c9416aac2a6b0731a3680eadfff3735fdaad396),
pinned to public benchmark **2.0.1**, commit
`2c9416aac2a6b0731a3680eadfff3735fdaad396`. The CSV is verified with SHA-256
before generation. No puzzles are excluded.

## What is Chess Puzzles?

Each puzzle supplies a FEN position and asks for the single best next move.
The public upstream task uses Inspect's `qa_agent`, whose only tool is
`submit_answer`, and scores accuracy with Inspect `exact()`. Released gold moves
are in the upstream CSV's `target` column.

## Adapter Features

- Standard-library task generation and verifier; no chess engine or GPU needed.
- Stable IDs `chess-puzzles-001` through `chess-puzzles-100` in CSV row order.
- Original question plus a clearly disclosed answer-file handoff.
- `--variant original` retains the upstream question verbatim and uses the
  upstream `submit_answer` tool; `--variant cli` keeps the file-answer handoff.
- `EpochChessAgent` runs Inspect in a separate host process, then writes the
  submitted answer into the Docker task. Harbor collects `/app/answer.txt` and
  grades it in a fresh container built from `tests/Dockerfile`.
- `--split parity` defaults to the original-prompt variant; the full split defaults
  to CLI. An explicit `--variant` overrides either default.
- The original variant uses registry names `epoch-ai/chess-puzzles-original__chess-puzzles-NNN`;
  CLI names remain `epoch-ai/chess-puzzles__chess-puzzles-NNN`. These names distinguish
  the two prompt variants and match the submitted datasets and recorded task checksums.
- `--split parity` selects rows 4, 14, 15, 18, 29, 32, 36, 82, 87 and 95,
  sampled with `sorted(random.Random(42).sample(range(1, 101), 10))` before runs.
- Lightweight Inspect 0.3.273 exact normalization, retaining its full MIT notice.
- Oracle writes released gold; targets stay in `tests/` and `solution/`, outside
  the agent image build context. The verifier image includes the grader and gold.
- Temporary task staging, overwrite protection and rejection of stale selections.

## Generated Task Structure

```text
datasets/chess-puzzles-separate/
├── chess-puzzles-001/
│   ├── instruction.md
│   ├── task.toml
│   ├── environment/Dockerfile
│   ├── solution/solve.sh
│   └── tests/
│       ├── Dockerfile
│       ├── test.sh
│       ├── grade.py
│       ├── scoring.py
│       └── record.json
├── ...
└── generation_manifest.json
```

Adapter code belongs at `src/chess-puzzles/` in the adapters repository.
Generated datasets, caches and full job logs are ignored and published separately.

## Run Evaluation / Harness

[Dataset draft PR #342](https://github.com/harbor-framework/harbor-datasets/pull/342) contains the full original-prompt and CLI variants as separate datasets, plus the original-prompt parity subset. Registry publication is pending; use local paths until publication. All commands below
run from the adapter package directory (`src/chess-puzzles/`). Harbor is an external
dependency; `uvx` selects the recorded runtime without changing a global install.

```bash
# Single-task oracle
uvx --from harbor==0.27.0 harbor run -p datasets/chess-puzzles-separate/chess-puzzles-001 -a oracle

# Full 100-task oracle (YAML selects oracle and four concurrent trials)
uvx --from harbor==0.27.0 harbor run -c run_chess-puzzles.yaml
```

No model API key is needed for oracle. Its expected result is 100 trials, zero
exceptions and mean reward 1.000. Results are saved under the printed `jobs/` path.

### Run EpochChessAgent on all 100 original prompts

From `src/chess-puzzles/`, generate the full original dataset in a fresh directory
and extract the commented job from [the reference YAML](run_chess-puzzles.yaml).
The default job remains oracle-only. This separate Harbor job uses the recorded
model settings on all 100 puzzles. The paired runner selects only ten.

```bash
uv run --locked --extra runtime --no-editable chess-puzzles --split full --variant original \
  --output-dir datasets/chess-puzzles-original
mkdir -p jobs
sed -n 's/^#| //p' run_chess-puzzles.yaml > jobs/epoch-original.yaml
uv run --locked --extra runtime --no-editable harbor run -c jobs/epoch-original.yaml --dry-run
```

For a paid run, start Docker and set `ANTHROPIC_API_KEY` in the host shell to a
**PPAPI key** for `https://app.ppapi.ai`. Keep the key out of the YAML. Run
the last command without `--dry-run` to make one attempt per puzzle.

## Usage: Create Task Directories

```bash
cd src/chess-puzzles
uv sync --locked --no-editable
uv run --locked --no-editable chess-puzzles --output-dir datasets/chess-puzzles-separate
```

`--output-dir` defaults to `datasets/chess-puzzles-separate` relative to the working directory.
Other flags: `--limit`, `--task-ids` (e.g. `7` or `chess-puzzles-007`), `--overwrite`,
`--data-path` for a verified offline CSV, and `--cache-dir`. Use a fresh output
directory when changing the selected task set. Answers are downloaded and inserted
into the oracle scripts during generation, not hardcoded in the source template.

Tasks generated before the separate-verifier migration must be regenerated. The
commands above and reference YAML use a new `datasets/chess-puzzles-separate`
directory to preserve earlier tasks and logs. The generator default and reference YAML now both use
`datasets/chess-puzzles-separate`. Do not reuse the old 0.25/shared-verifier job as evidence
for the new layout.

Both task variants declare `artifacts = ["/app/answer.txt"]` and
`verifier.environment_mode = "separate"`. Only that file is declared as a submission;
the grader reads it at the same absolute path in its fresh container. Harbor also
collects its conventional `/logs/artifacts` directory, which this grader does not
read. Verifier scripts and gold data are bundled at image build time, rather than
uploaded into the agent environment. The verifier uses the same Python base image
and unchanged standard-library scoring code. No model credentials are needed.
Verifier networking follows Harbor's default: the grader makes no network requests,
but no runtime network blockade is claimed. This avoids the extra network-control
sidecar and kernel-probe requirements of `network_mode = "no-network"`. The original
agent container's Compose `network_mode: none` is unchanged.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| epoch-chess-v2@2.0.1-adapter-0.2.0 | anthropic/claude-haiku-5-5 | accuracy (0–1) | 3 per side | 10 / 100 | 0.266667 ± 0.033333 | 0.200000 ± 0.057735 |

**Round 3 is flagged for review.** The table retains all three recorded rounds.
Original accuracies were `[0.3, 0.3, 0.2]` and Harbor accuracies were `[0.3, 0.2, 0.1]`.
See [round comparability](#round-comparability) before interpreting the pooled scores.

We chose ten positions before inference using the [announced sampling plan](https://github.com/harbor-framework/adapters/pull/109#issuecomment-6964345148).
This uses the upper end of the [contribution guide’s 5–10% sampling range](https://www.harbor-index.org/contribute)
and limits the three paired rounds to 60 model attempts instead of 600. Each
puzzle moves one run’s accuracy by 0.1. The overlap check has limited resolution,
so we also report individual disagreements below.

The table reports sample SEM across three run accuracies. As a supplemental comparison,
the **paired-run accuracy MSE is 0.006667**: `mean((original_runs[i] - harbor_runs[i])**2)`
for the three corresponding rounds, with accuracy on the 0–1 scale. This is squared
accuracy, not SEM, per-puzzle disagreement, or an acceptance threshold.

The accuracy ranges overlap (original 0.20–0.30, Harbor 0.10–0.30).

**Scores differed on 6 of 30 puzzle–round pairs (20%).** Both sides were correct on 4 pairs
and both were wrong on 20. The original alone solved puzzle 95 in rounds 1
and 3 and puzzles 32 and 36 in round 2. Harbor alone solved puzzle 14 in
rounds 1 and 2. In round 1 both sides scored 3/10 despite those differences.

We checked the [saved Inspect logs](https://huggingface.co/datasets/tyxalan/chess-puzzles-parity/tree/291865768d7e6535cd86127e2fc2f5df0f2726c1/adapters/chess-puzzles/original_parity)
and [Harbor submissions and verifier records](https://huggingface.co/datasets/tyxalan/chess-puzzles-parity/tree/291865768d7e6535cd86127e2fc2f5df0f2726c1/adapters/chess-puzzles/harbor_parity).
For all six disagreements, the moves already differed at `submit_answer`.
All 30 Harbor submissions matched the archived `answer.txt` and verifier input.
The final scores on both sides agreed with the reference moves.

- **14** (reference `f5d4`). In rounds 1 and 2 the original submitted `f5g3`
  and Harbor submitted `f5d4`. In round 3 both submitted `f5g3`. The original
  reached `max_tokens` before continuing and submitting in that round.
- **95** (reference `g1d4`). The original submitted `g1d4` in all three rounds.
  Harbor submitted `e2c4` in rounds 1 and 3. In round 2 Harbor returned two
  identical `g1d4` tool calls in one response and received one score.

Across both puzzles and all three rounds, all 12 final responses ended with
`tool_use` (Inspect `tool_calls`). Each tool returned the submitted move.
The logs establish where the answers diverged. They do not establish why.

All 60 formal attempts completed without a sample error or time limit. We checked
the full initial request body for all 30 task pairs, Harbor's answer artifacts,
separate-verifier results and reference scoring. Sanity is excluded: five tasks per
side, original 1/5 and Harbor 0/5. Forced submission and compaction were not exercised
in the retained real-model cohort; those branches remain covered by offline tests.

The final statistics retain rounds 1 and 2 and use a full new paired round 3.
That pair replaced an earlier operator-interrupted/recovered third round under a
plan recorded before execution, regardless of scores. Both sides completed all ten
puzzles without operator cancellation. Normal wrong answers and one refusal retain
reward 0. Superseded attempts and their recovery records remain archived outside
these statistics; no history was deleted.

See the [results and audit summary](validation/parity-results-2026-12-02.json) and
[structured parity record](parity_experiment.json). The summary includes per-puzzle
scores and the complete evidence archive's SHA-256. [Full raw evidence](https://huggingface.co/datasets/tyxalan/chess-puzzles-parity/tree/291865768d7e6535cd86127e2fc2f5df0f2726c1/adapters/chess-puzzles) is available at fixed Hugging Face revision `291865768d7e6535cd86127e2fc2f5df0f2726c1`. A fresh public download matched all 2,565 file checksums, including native model logs and the oracle evidence.
The [shared-library submission](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/343) links this mirror: the shared repository rejected additions because it exceeds its 1,000,000-file limit. No accepted evidence commit in the shared library is claimed. Dataset files are submitted in [PR #342](https://github.com/harbor-framework/harbor-datasets/pull/342); registry publication remains pending and USD cost is unknown.
Run-score ranges overlap, but overlap alone
does not establish equivalence. These results cover the ten-task subset with shared
reduced budgets and local context counting, not Epoch's published 1M-token setting.
All 65 model calls in the 60 formal attempts (33 original and 32 Harbor)
requested and returned `claude-haiku-5-5` through PPAPI. Anthropic lists this
[API ID](https://platform.claude.com/docs/en/models/overview) and uses
[fixed IDs without dates from Claude 4.6 onward](https://platform.claude.com/docs/en/about-claude/models/model-ids-and-versions).
The logs identify the requested and returned model. They cannot independently
verify the gateway’s upstream routing.

### Round comparability

Rounds 1 and 2 ran on **2026-11-26 UTC** and round 3 ran on **2026-12-02 UTC**.
For each puzzle the first request body matched across both sides and all three
rounds, excluding the per-request `x-irid` header. The API reported different
first-call input totals in round 3 on six original and four Harbor attempts.
These totals include cache reads and writes.

| Puzzle | Rounds 1–2, both sides | Round 3, original | Round 3, Harbor |
|---|---:|---:|---:|
| 4  | 611 | 672 | 672 |
| 14 | 607 | 904 | 607 |
| 18 | 612 | 675 | 675 |
| 29 | 619 | 674 | 674 |
| 36 | 614 | 911 | 911 |
| 82 | 612 | 1,120 | 612 |

- On puzzles **4, 18 and 29**, all eight calls across both sides lacked a
  structured `thinking` block. Only those calls had an `aigw_` prefix in response
  `metadata.user_id`, and their `output_tokens_details` was null. Original 29
  returned plain text beginning with `[thinking]`. Harbor 29 submitted after
  12 output tokens.
- On **original 36**, the second call took 907 seconds and mentioned checking
  Lichess. The only tool offered was `submit_answer`. The log shows no search
  call and cannot establish whether a lookup occurred. Both sides solved 36.

The cause of these differences is unknown. For comparison, rounds 1–2 alone
give original 30% and 30% (mean 30% ± 0 pp SEM) and Harbor 30% and 20%
(mean 25% ± 5 pp SEM). Using those two rounds as primary evidence, with
round 3 reported separately, is subject to maintainer acceptance.

### Matched settings

Both sides use the same verified 2.0.1 source snapshot, Inspect version, endpoint
and model settings. Original evaluation uses the upstream CSV and scorer. Harbor
gives the solver only the position, disables host-side scoring and checks its
submitted answer in Docker. CLI-agent experiments remain separate.

The original-side entry point is a wrapper around upstream `chess_puzzles()`, not
an unmodified `inspect eval` command. Both sides explicitly set the same response
cap, cumulative solver budget, compaction threshold and Inspect time limit. Both
use two SDK HTTP retries, zero outer Inspect retries and zero sample/trial retries.
The zero-retry setting is applied to the model instance as well as `eval_async`:
Inspect's `count_tokens()` and native compaction read the instance configuration;
setting only the evaluation override leaves their retry loop unbounded.
These wrapper settings are recorded with source, task and dependency fingerprints.
Any reduced solver budget must be disclosed against upstream's published 1M setting.

The supplied profiles explicitly select `"token_count_mode": "local"`. This is a
shared compatibility change on **both** sides, not an unmodified upstream run:
PPAPI's counting endpoints returned 503 in the interface checks, while ordinary
generation succeeded. `provider` mode remains available; a 503 never silently
changes the counting mode. Missing mode fields in older profiles retain `provider`.

Local mode uses `tiktoken==0.14.0`, `o200k_base`, on the pinned Anthropic provider's
count-time message representation, including roles and function-call arguments,
serialized as compact JSON. It returns `ceil(tokens * 1.1)` (algorithm
`anthropic-json-o200k-1.1-v1`). The 10% buffer is a heuristic, **not** a measured
error bound or a guarantee of overcounting Haiku. Readable thinking is counted as
text; opaque signatures/redacted thinking are omitted following the pinned
provider's own counting normalization. They are not removed from generation.
Only text/reasoning/tool-call inputs are supported; other content is rejected.

Inspect's existing compaction logic still uses actual input usage (including cache
reads/writes) as the baseline after each response and estimates newly added messages.
The upstream solver's output budget still uses actual `usage.output_tokens`.
Counting never replaces usage or billing data. `token-counts.jsonl` records estimates,
sample IDs and omitted opaque-block counts without text, signatures or credentials;
`outcome.json` records the mode and compaction events. Native Inspect logs retain
the actual usage and conversation. A changed mode/algorithm requires a new experiment
directory. Agreement here establishes parity under this shared compatibility setup,
not equivalence to the original provider counter. Review compaction events before
interpreting model scores; remote-versus-local count accuracy is still unmeasured.
Inspect has a second counter for diagnostic `reasoning_tokens` when the API does
not provide a thinking-token breakdown. The same instance's SDK counting method
also estimates that value locally, with `purpose: reasoning_usage_estimate` in the
audit. It never changes the API-reported total input/output/cache usage or solver
budget. Native thinking-token details, when supplied, remain untouched.

Individual `estimated_tokens` audit rows can count only a new message segment, or
serve the diagnostic thinking counter; they are not necessarily the full input
used for a compaction decision. Do not compare their maximum directly with the
200k threshold or divide them by the next response's input usage as an error rate.
That comparison needs aligned message scopes, system/tool overhead and cache
read/write usage. Inspect compaction events and the complete generation traces
during sanity; absence of compaction is an observation, not a guaranteed bound.

```bash
uv sync --locked --extra runtime --no-editable --reinstall-package harbor-chess-puzzles-adapter
# Copy the recorded settings into a fresh local file. Check any existing overrides.
cp -n parity_settings.used.json parity_settings.local.json
diff -u parity_settings.used.json parity_settings.local.json
# Downloads/verifies upstream source and creates the ten original-prompt tasks.
uv run --locked --extra runtime --no-editable chess-puzzles-parity --settings parity_settings.local.json prepare
# Optional authenticated model-list lookup, with a hidden key prompt; no inference.
uv run --locked --extra runtime --no-editable chess-puzzles-parity --settings parity_settings.local.json models
# Small paid interface check; no benchmark scores (64/256/256 output caps).
# Omitting --execute only prints the plan; failure stops before later requests.
uv run --locked --extra runtime --no-editable chess-puzzles-parity --settings parity_settings.local.json probe --execute

# Review local overrides and confirm the budget before paid runs.
# These commands prompt for the key if ANTHROPIC_API_KEY is not set.
uv run --locked --extra runtime --no-editable chess-puzzles-parity --settings parity_settings.local.json run-pair --phase sanity --execute
uv run --locked --extra runtime --no-editable chess-puzzles-parity --settings parity_settings.local.json run-pair --phase formal --round 1 --execute
# Inspect both sides' logs before continuing with rounds 2 and 3.
uv run --locked --extra runtime --no-editable chess-puzzles-parity --settings parity_settings.local.json run-pair --phase formal --round 2 --execute
uv run --locked --extra runtime --no-editable chess-puzzles-parity --settings parity_settings.local.json run-pair --phase formal --round 3 --execute
uv run --locked --extra runtime --no-editable chess-puzzles-parity --settings parity_settings.local.json report
```

The `probe` action tests the selected counting mode, one automatic-tool streaming request and
explicit forced-tool requests in non-streaming and streaming modes. It sends three
fresh diagnostic conversations through the pinned Inspect Anthropic provider with
SDK retries disabled. The requested output caps total 576 tokens; this is not a
guarantee about provider billing. Probe logs are separate from parity and do not
establish multi-turn thinking or compaction compatibility. No key is saved.
With local mode, a passed counting check is explicitly a **local estimate**;
the report lists the provider counting endpoint as untested, not working.

The probe prints each request's stage and saves progress to `result.json` before
waiting. Each request has a 180-second limit and no SDK retries. A timeout stops
the full probe; subsequent checks were not attempted. To isolate a failing stream
without repeating it, run only the non-streaming control:

```bash
uv run --locked --extra runtime --no-editable chess-puzzles-parity --settings parity_settings.local.json probe --probe-check forced_nonstreaming --execute
```

This selected check requests at most 256 output tokens and is explicitly marked
`single_check`; success is not a full-probe pass. It does not change the solver,
benchmark settings, or formal parity plan. Run the full probe successfully before
starting sanity.

For a visible upstream checkout beside this repository, check out commit
`2c9416aac2a6b0731a3680eadfff3735fdaad396` in `chess-puzzles-upstream` and set
`source_dir` in a git-ignored `parity_settings.local.json` to that checkout. The examples above all pass
`--settings parity_settings.local.json`. The [recorded profile](parity_settings.used.json)
contains the portable inputs from the [frozen experiment settings](https://huggingface.co/datasets/tyxalan/chess-puzzles-parity/blob/291865768d7e6535cd86127e2fc2f5df0f2726c1/adapters/chess-puzzles/parity_settings.json).
Omit `source_dir` to use the verified cache. Keep credentials out of both files.
The default `parity_settings.json` is a separate template with unset budgets. Both sides
verify and import that same snapshot; they share this package's locked environment.
There is no need to install the upstream package into a second environment.

The recorded profile uses a 32,000 response cap, 64,000 cumulative solver
budget, 200,000 compaction threshold and 7,200-second Inspect limit. It is a reduced
budget experiment relative to Epoch's 1M setting. Because budget is checked after
responses, allow for roughly 64k + 32k + 16k output tokens per attempt without
compaction or retries. Check real logs rather than assuming compaction never fires.

The pair runner executes original Inspect first, then Harbor Docker, using one
attempt per selected puzzle and concurrency 1. It records separate phase/round
folders, rejects configuration drift, and requires each preceding pair to finish
before starting the next. `prepare` and `run-pair` use the same `--output-dir`
(default `datasets/chess-puzzles-parity-separate`); existing tasks are checked for
the new manifest, separate mode, answer artifact, default verifier networking, and build definition
before use. The default experiment directory is `jobs/chess-puzzles-separate-parity`.
Five sanity tasks run once per side;
the ten formal tasks run three times per side (10 + 60 attempts). Raw Inspect logs,
Harbor trial logs, usage and per-puzzle scores are retained under `jobs/`.
`report` writes the accuracy arrays, sample SEM, per-puzzle results and disagreements
to `comparison.json`. Newly generated reports include `paired_run_accuracy_mse`,
the average squared difference between matching rounds on the 0–1 scale.
The original archived report predates this field.
It refuses incomplete or simulated results and does not automatically declare parity.
An all-zero result or overlapping ranges alone is not evidence of a faithful adapter.
Usage records retain uncached input, cache reads, cache writes and output separately;
missing prices remain unknown instead of being replaced by a guessed cost.

Inspect owns the per-puzzle time limit on both sides. Harbor's outer limit adds
300 seconds for worker startup and cleanup. An Inspect cutoff is recorded with
`sample.limit`, a null reward and an incomplete round, never counted as a wrong
chess answer. The upstream token-budget fallback to `submit_answer` remains a valid
attempt and is still scored normally.

Empty or cancelled key input creates no attempt directory. If a run fails later,
`failure.json` records its stage and all native logs remain. After diagnosing a
transient infrastructure failure, explicitly repeat that incomplete pair with:

```bash
uv run --locked --extra runtime --no-editable chess-puzzles-parity --settings parity_settings.local.json run-pair \
  --phase formal --round 2 --execute --retry-failed \
  --retry-reason "Confirmed temporary provider outage; retrying both sides"
```

This archives the failed pair under `failed-attempts/`, retains completed earlier
rounds and reruns both sides of the failed round. It can incur additional API cost.
Completed rounds cannot be replaced to improve scores. Code or settings changes
require a new experiment directory; do not mix old and new runs. A forcibly killed
process may leave no `failure.json`; inspect that attempt before any manual recovery.

Coordinate model, settings, task selection and budget with the Harbor team before
paid runs. Follow the symmetric 5–10-task pilot, full-run and repeated-run sequence.
At least two runs per side (three preferred), sample SEM and overlapping run-score
ranges are required. Oracle success does not establish parity.

## Notes & Caveats

### Standard agent check on Harbor

We ran each agent once on the ten CLI tasks with PPAPI’s `claude-haiku-5-5`
on December 19, 2026 (Pacific time). Both runs are separate from the paired
`qa_agent` comparison. Neither has an original-side counterpart.

| Agent | Trials | Submitted | Correct | Wrong move | Missing | Trials with exceptions |
|---|---:|---:|---:|---:|---:|---:|
| [Claude Code 2.1.352](validation/claude-code-2026-12-19.json) | 10 | 3 | 0 | 3 | 7 | 8 |
| [OpenCode 1.19.6](validation/opencode-cli-2026-12-20.json) | 10 | 9 | 1 | 8 | 1 | 1 |

We generated CLI tasks with `--split parity --variant cli` and checked all 90
files against the [dataset revision](https://github.com/harbor-framework/harbor-datasets/tree/a54d85d472e07f61813798b3cabde9642193ff08/datasets/chess-puzzles).
The ten task checksums matched across agents. Both used Harbor 0.27.0, read-only
Linux arm64 binaries, an 8,192-token response cap, a 1,800-second agent limit
and no Harbor retries. All 20 rewards were valid under Harbor’s error policy.
For all 12 submissions, the last write matched the artifact and the separate
verifier’s input. We reproduced all rewards with Inspect’s exact scorer.

**OpenCode.** We ran tasks serially, starting with 4 and 14. Both submitted
wrong moves and both counted. We then ran the other eight with the same
settings. We requested disabled thinking with high effort and limited the
build agent to five steps. OpenCode quoted the full task instruction.
On puzzle 32 it wrote `e4f6` once and earned 1. Of the eight incorrect
submissions, three were legal alternatives and five were illegal moves.
Legality was checked after scoring and did not affect rewards.

The client logged ten response-header timeouts across puzzles 4, 18, 29 and
95. All four eventually submitted. Puzzle 82 had a Docker out-of-memory event
followed by exit 137. No answer was saved, so its zero and exception are
included. We did not rerun it.

**Claude Code.** We used low effort and ran puzzle 4 first, then up to three
trials concurrently. Seven trials used four turns of 8,192 thinking tokens
without calling a tool. Puzzle 87 hit the output limit after writing twice.
The verifier graded its last answer. These eight exceptions limit what we can
infer about chess ability. The clients also differed in tool access, thinking
settings and concurrency, so the change in submission rate cannot be attributed
to one setting.

We kept all diagnostic trials separate. An earlier Claude Code check with the
default budget timed out on puzzle 4. At a 32,000-token response cap, puzzles
4 and 14 ended with connection errors and invalid rewards. Two further checks
of puzzle 4 used a 600-second stream idle limit, one with an extra instruction
to submit immediately. Both hit the 1,800-second limit without submitting.

### Closed-book limits and trajectory review

The CLI task prohibits engines, code and web searches. Its image still has a
shell and network access, so the instruction alone cannot enforce closed-book
play. We disabled shell, web and subagent tools for Claude Code and allowed
only file edits matching `**/answer.txt` in OpenCode. The grader reads only
`/app/answer.txt`.

We cross-checked the CLI events and native session logs. Claude Code recorded
four writes and one read. OpenCode recorded ten writes, including two on
puzzle 15. All recorded tool calls targeted `/app/answer.txt`. We found no
evidence of engine use. Puzzle 82 has a partial session with no completed
model step.

### Verification and limitations

Validation on 2026-11-21, using **Harbor 0.27.0**, local Docker Desktop and the
unmodified `python:3.12-slim-bookworm` base image: **100/100 CLI oracle**,
**0 exceptions**, **0 retries**, mean **1.000**. Puzzle `chess-puzzles-004`
also passed six controls across original and CLI variants: gold **1**,
known-wrong **0**, missing answer **0**. Controls check that grader/gold are absent
during the agent phase and that agent-written grading files and an unrelated
workspace file do not carry into the separate verifier. The full run uses
unmodified generated solutions and graders. See the [screenshot](validation/oracle-2026-11-21.jpg),
[oracle evidence](validation/harbor-027-oracle-2026-11-21.json) and
[validation record](validation/harbor-027-review-2026-11-21.json).

The November 21 and December 2 validations passed **82** and **86** unit
tests respectively. Harbor lint found no issues in 101 generated tasks in
the November validation.
Six scenarios through the real Anthropic provider against a loopback fake passed:
submission, continuation, forced answer, compaction, API error and timeout.
Requests matched across sides and remote count calls remained zero. These are
offline validations. The completed three-round real-model results are reported
above. The dataset and evidence links are in `parity_experiment.json`.
The shared-library draft points to the pinned evidence mirror. The actual
USD cost is unknown.

The earlier separate-verifier run on **Harbor 0.26.0** (2026-11-20) also passed
100/100 oracle; its [historical evidence](validation/separate-verifier-oracle-2026-11-20.json)
is retained separately. The current run uses 0.27.0 and default verifier networking.

Historical shared-verifier oracle on 2026-11-16: **100/100**, **0 exceptions**, **0 retries**, mean
reward **1.000**, approximately **2m47s**, using Harbor 0.25.0 and Docker Desktop
on macOS with the unmodified `python:3.12-slim-bookworm` task image.
See [screenshot](validation/oracle-2026-11-16.png) and
[summary with task checksums](validation/oracle-summary.json).

- Scoring follows 2.0.1 normalized exact matching, not raw UCI equality or 2.1.0
  SAN parsing. Case, punctuation, whitespace and articles follow pinned Inspect.
- The [task template](src/chess_puzzles/task-template/task.toml) gives the agent
  1,800 seconds by default. The [paired runner](src/chess_puzzles/parity.py)
  sets a 7,200-second Inspect limit on both sides and overrides Harbor's outer
  timeout to 7,500 seconds for worker startup and cleanup. The optional
  100-puzzle job uses the same limits. Token budgets are independent.
- No upstream LICENSE is present at the selected snapshot. Resolve source/data
  reuse permission before dataset publication. Upstream data is downloaded at
  generation time, not committed in this adapter package.
- The score ranges overlap on the ten-task subset. The [round 3 observations](#round-comparability)
  limit what can be inferred from the three-round comparison.
- For Haiku 5.5 the request omits `reasoning_effort`, leaving thinking at the
  model default. A structured thinking block was absent on some round 3 calls.
  Inspect 0.3.273 drops forced tool choice when explicit `reasoning_effort` is
  set; the runner rejects that combination until a symmetric provider fix is
  verified. Offline request tests cover the default and forced tool requests.
- Anthropic SDK 1.x is required: SDK 2.x changes `MessageParam` into a union that
  cannot be constructed by this Inspect version. `uv.lock` pins the tested SDK.
- The recorded run configuration is in `parity_settings.used.json`. The upstream cumulative
  token budget is checked after responses and permits a final
  16,000-token submission request; it is not a strict billing cap.
- The documented parity endpoint is `https://app.ppapi.ai` (Anthropic, no `/v1`
  suffix), from [Parity API Instructions](../parity_api_instructions.md).
  Minimal real calls confirmed Haiku generation/tool submission, but the separate
  counting endpoint returned 503. These interface probes are not real puzzle parity.
- Haiku 5.5's [official migration guide](https://platform.claude.com/docs/en/models/haiku-5-5/migration-guide)
  explicitly supports forced tool calls. Do not change upstream's forced submission
  to `auto` merely by analogy with other Claude models.
- The same guide says Haiku thinking blocks are bound to their conversation prefix.
  Inspect 0.3.273's binding workaround does not cover this Haiku model. Real
  compaction compatibility is still unverified: simulated summaries verify control
  flow, not provider signature validation. Resolve any incompatibility symmetrically
  before formal runs; retain the upstream solver and document provider changes.
- A complete three-stage real API probe was not established before the recorded
  cohort. The completed puzzle runs exercised authentication, local counting,
  streaming and ordinary tool submission. They did not exercise forced submission
  or compaction; those branches are covered by offline tests only. This is a
  disclosed gap against the proposed probe sequence, not a claim of full proxy
  compatibility. A successful model listing or early puzzle submission is not
  enough to verify the remaining branches.
- Local counting is an explicit experiment deviation shared by both wrappers.
  The 2.0.1 source snapshot, prompts, scorer and output-budget logic are unchanged.
  A large compaction threshold does not prove compaction cannot occur. Local counts
  and model-reported usage need not agree, especially for opaque thinking content.

## Installation / Prerequisites

Python 3.13+, uv, and Docker Desktop running. The generator has no third-party
runtime dependencies. Install the optional `runtime` extra for custom-agent/parity
evaluation; all versions are recorded in `uv.lock`.
First generation and container-image download require network access. A GPU,
Stockfish and model credentials are unnecessary for oracle.

```bash
# After `chess-puzzles-parity prepare`, run tests using its verified source cache.
# Reinstall after editing source when using --no-editable.
uv sync --locked --extra runtime --no-editable --reinstall-package harbor-chess-puzzles-adapter
# Cache the public vocabulary before tests deliberately block network requests.
uv run --locked --extra runtime --no-editable python -c 'import tiktoken; tiktoken.get_encoding("o200k_base")'
CHESS_PUZZLES_CSV=.cache/chess-puzzles/2c9416aac2a6b0731a3680eadfff3735fdaad396/bench/task/chess_puzzles/puzzles.csv \
  uv run --locked --extra runtime --no-editable pytest -q

# End-to-end original/Harbor simulations; Docker, no API credentials.
# Covers submit, continuation, forced answer, wrong answer, compaction and timeout.
uv run --locked --extra runtime --no-editable python tests/offline_smoke.py

# Real Anthropic provider against a loopback fake + actual Harbor/Docker.
# All count endpoints fail; local mode must send only /v1/messages requests.
uv run --locked --extra runtime --no-editable python tests/offline_local_count_smoke.py

# Separate-verifier Docker controls on puzzle 004, for both variants:
# gold -> 1, wrong -> 0, missing -> 0, with agent-workspace isolation checks.
# --full additionally runs all 100 unmodified generated CLI oracle solutions.
uv run --locked --extra runtime --no-editable python tests/offline_verifier_smoke.py --full
```

## Troubleshooting

- Offline count tests require the tokenizer's public vocabulary to be cached first:
  `uv run --locked --extra runtime --no-editable python -c 'import tiktoken; tiktoken.get_encoding("o200k_base")'`.
  This downloads vocabulary data if missing; it does not call a model API.
- `Task exists`: reuse the generated tasks, or regenerate the same set with
  `--overwrite`. Changing the selection requires a fresh directory.
- Missing task path: use the directory printed by generation; do not mix
  `datasets/chess-smoke` with `datasets/chess-puzzles`.
- Docker connection error: start Docker Desktop and check `docker info`.
- A missing answer produces `missing_answer` and a verifier reward of zero.
  Check Harbor’s `reward_valid` flag before counting it. A network failure can
  invalidate the score. A verifier crash removes stale reward and exits nonzero.
- Checksum mismatch: restore the pinned CSV, rather than updating the expected hash.
- macOS editable-import issue: retain `--no-editable` in the uv commands.

## Citation

```bibtex
@misc{epochai_chess_puzzles,
  title={Chess Puzzles},
  author={{Epoch AI}},
  url={https://github.com/epoch-research/chess-puzzles-mirror}
}
```

## Authors & Contributions

Yuxuan Tang (tangalantt@gmail.com): adapter contributor.
Original benchmark: Epoch AI. The Inspect-derived scorer retains its MIT notice.
