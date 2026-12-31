# BrowseComp → Harbor Adapter

## Overview

This adapter converts OpenAI **BrowseComp** into Harbor tasks, preserving Zhenheng Tang's contribution from [Harbor PR #1521](https://github.com/harbor-framework/harbor/pull/1521) in [Adapters PR #62](https://github.com/harbor-framework/adapters/pull/62).

Version 0.3 exports **content-free scaffolds for all 1,266 tasks** and resolves selected records only in a private runtime launcher. Each agent receives its current question; the expected answer and grader run in Harbor's separate verifier. The historical three-run 30-task comparison and separate full-dataset oracle record remain unchanged and do not describe this new runtime. The new grader protocol `2026-12-18.v1` uses the official grading template and pinned OpenAI judge; it has no new model parity result. Dataset publication, package convergence with #44 and acceptance of the historical parity methodology remain pending.

## What is BrowseComp?

[BrowseComp](https://openai.com/index/browsecomp/) is OpenAI's benchmark for difficult browsing questions whose answers are short and verifiable. Its reference implementation is [OpenAI simple-evals](https://github.com/openai/simple-evals/blob/652c89d0ca9df547706735883097e9537d40dc47/browsecomp_eval.py).

The trusted launcher reads the official encrypted `browse_comp_test_set.csv`, verifies SHA-256 `7b24471cd5b3eb2a46830a14802b5c029ea62f488ff75a0f88af7923d1454abf` and the 1,266-row count, then decrypts only selected rows. A local CSV receives the same mandatory checks; scaffold export requires no dataset download. BrowseComp-Plus is outside this adapter's scope. Refer to the upstream code license and dataset terms before redistributing benchmark material.

## Adapter Features

- Exports stable public selectors `browsecomp_001` through `browsecomp_1266`, with no real question, answer, encrypted row payload, or resolved verifier secret in the scaffolds.
- Supports offline `--output-dir`, `--limit`, `--overwrite`, `--task-ids`, and `--split {test,parity}`. The parity split retains this contribution's historical first 30 rows.
- Uses `browsecomp run` with **Harbor 0.28.0** to resolve selected local/registry scaffolds, prepare private temporary tasks, and launch Harbor from the same environment.
- Transfers `/app/answer.txt` as the grading artifact to a **separate verifier**. Expected answers and judge credentials are excluded from the agent build context; an oracle-only reference file is staged privately for reference-solution jobs.
- Uses the verbatim official `GRADER_TEMPLATE` and pinned `gpt-4.1-2025-04-14` judge by default, with a strict verdict parser and distinct verifier errors for invalid judge output or failed calls. Explicit `strict` mode is reserved for API-free plumbing checks.
- Appends a generic instruction permitting ordinary factual research while forbidding benchmark-specific answer lookup. A versioned known-source list and retained-log audit support review; **they do not enforce network blocking**.

Python code lives under `src/browsecomp/src/browsecomp/`. Checksum/selector loading and private staging follow Zhengyang Guo (Brian, @JoyboyBrian)'s [related #44 implementation at eab4f470](https://github.com/harbor-framework/adapters/tree/eab4f47041f7977126683d632f6fdcfd86f8765f/src/browsecomp), retaining attribution and OpenAI's MIT notice. This contribution keeps its own IDs, answer-file instructions and historical evidence; its new grader adopts the official protocol described below. #44's candidate implementation, one-shot protocol and results are not attributed to it.

## Generated Task Structure

```text
datasets/browsecomp-scaffolds/
└── browsecomp_001/
    ├── scaffold.json             # row selector, checksum and scaffold schema
    ├── task.toml                 # separate verifier, answer artifact, launcher guard
    ├── instruction.md            # generic launcher notice; no question
    ├── environment/
    │   └── Dockerfile
    ├── solution/
    │   └── solve.sh              # guarded; no public reference answer
    └── tests/
        ├── Dockerfile            # isolated verifier build context
        ├── test.sh
        └── test_outputs.py       # unresolved placeholders in public export
```

`browsecomp run` creates private temporary copies of selected scaffolds. It writes the current question into the staged instruction and gold into `tests/`, outside `environment/`. For oracle jobs it also supplies a private reference file under `solution/`; ordinary solver jobs receive no such reference. Harbor transfers the saved answer artifact to the separate verifier. The launcher removes its temporary staging directory after Harbor exits.

Public scaffolds are guarded against plain `harbor run`: use the launcher rather than setting its guard variable manually. Keep decrypted runtime tasks, run artifacts, submissions and verifier logs private.

## Run Evaluation / Harness

### Dataset registry

[Historical dataset PR #226](https://github.com/harbor-framework/harbor-datasets/pull/226) predates content-free scaffolds and separate verification; it is not a publishable export of this runtime. Regenerate content-free scaffolds after the grader changes and package ownership with #44 are settled. This adapter does not claim registry publication. The scaffold proposal in [related dataset PR #340](https://github.com/harbor-framework/harbor-datasets/pull/340) belongs to #44 and is not this contribution's dataset publication. After maintainers publish an approved scaffold dataset, put its actual ID in a Harbor job configuration and pass that configuration to `browsecomp run`.

### Local scaffolds and configurations

Run these commands from the adapters repository root. Install the locked runtime group and generate scaffolds before launching:

```bash
uv sync --project src/browsecomp --group runtime --locked
uv run --project src/browsecomp browsecomp \
  --output-dir datasets/browsecomp-scaffolds

# One representative oracle task, with strict-only verifier and no model key
uv run --project src/browsecomp --group runtime browsecomp run \
  -c src/browsecomp/run_browsecomp.yaml \
  --csv-path /path/to/private/browse_comp_test_set.csv
```

`--dataset-path` aliases runtime `--csv-path`. If neither is supplied, the trusted host downloads the official encrypted CSV and performs the same checksum validation. Use `--env-file /path/to/private.env` when credentials are required by an explicitly authorized model/judge job.

The reference configs are relative to the repository root. `run_browsecomp.yaml` selects `browsecomp_001` with the oracle; `run_browsecomp_parity.yaml` selects the historical first 30 rows with Claude Code. The latter is a configuration for future jobs, not evidence of a fresh parity result. The original October configs are preserved under `historical/`.

Job outputs and artifacts remain under the configured `jobs_dir`; the launcher records the answer-source policy version and digest there. A recorded policy is not evidence that network blocking was applied. Plain `harbor run` on a public scaffold is deliberately unsupported.

## Usage: Create Task Directories

From the adapters repository root:

```bash
cd src/browsecomp
uv sync

# Export all 1,266 content-free scaffolds, without downloading the CSV
uv run browsecomp --output-dir ../../datasets/browsecomp-scaffolds

# Historical fixed-prefix parity selectors only
uv run browsecomp --split parity --output-dir ../../datasets/browsecomp-parity-scaffolds

# Selected stable IDs
uv run browsecomp --task-ids browsecomp_001,browsecomp_010 \
  --output-dir /path/to/scaffolds
```

The default split is `test` and the default output is `datasets/browsecomp-scaffolds/` at the repository root. `--limit` restricts the selected IDs, `--task-ids` intersects with the chosen split, and `--overwrite` explicitly replaces generated scaffolds. Supply an official CSV to the **runtime** `run` subcommand, not to scaffold export. Export rejects directories containing legacy or resolved tasks, including unselected tasks, so use a fresh directory before adding registry documentation or manifests.

## Comparison with Original Benchmark (Parity)

### Historical results

These results are carried over from the April 2026 submission. They cover the **first 30 questions**, corresponding to original indices 0–29 and Harbor IDs `browsecomp_001`–`browsecomp_030` (30/1,266, approximately 2.37%). This is a fixed prefix, not a random sample or a full-dataset model evaluation. `parity_experiment.json` preserves the original date and run arrays.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original (mean ± sample SEM) | Harbor (mean ± sample SEM) | Harbor correct / scored |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `claude-code@2.1.79` | `claude-haiku-4-5-20251001` | Accuracy (%) | 3 per side | 30 | 24.4 ± 2.2 | 22.2 ± 1.1 | 7/27, 7/30, 6/28; headline uses 30 scheduled per run |

Original run scores are `[26.67, 20.0, 26.67]`; Harbor scores are `[23.33, 23.33, 20.0]`, in percentage points. These ranges overlap, satisfying the guide's numerical overlap criterion. **Overlap alone does not resolve protocol differences or establish acceptance of matched parity.**

| Historical Harbor run | Correct / scheduled | Correct / scored | Missing rewards | Recorded errors |
| --- | --- | --- | --- | --- |
| v39, Try 1 | 7/30 | 7/27 | 3 | 10 agent timeouts, 3 runtime errors |
| v41, Try 2 | 7/30 | 7/30 | 0 | 7 agent timeouts |
| v44, Try 3 | 6/30 | 6/28 | 2 | 4 agent timeouts, 2 Daytona errors |

Reported Harbor accuracy uses all 30 scheduled tasks as its denominator. Some timeout trials still have verifier rewards. The second run archive includes 37 trial directories after retries; its root result selects the reported set of 30. These error-bearing records are retained as historical evidence rather than presented as clean repeated runs. The five missing rewards are unscored infrastructure cases, not established incorrect answers. A scored-only sensitivity calculation uses 7/27, 7/30 and 6/28, giving **23.56 ± 1.30 percentage points (sample SEM)**; this assumes every recorded reward is valid and does not replace the historical arrays or repair their grading limitations.

Harbor trajectories identify Claude Code 2.1.79 and the dated Haiku model. Original run arguments identify `claude_code`, a Haiku alias, temperature 0.0, and **gpt-5-mini as judge**; surviving run-three response metadata identifies the dated Haiku solver. Historical Harbor configurations select **claude-haiku-4-5 as judge**, a 600-second solver timeout, and 100 turns on Daytona. Original installation/version, prompts, tools, limits, effective judge routing, and retry policies cannot all be reconstructed from the linked sources. The table retains the historical agent label; it does not certify identical installations on both sides.

### Separate oracle evidence

The archived April 6, 2026 oracle job records **1,266 trials, zero errors, mean reward 1.0**. Its directory is named `oracle_1266_all_tasks_3 passed`; this is one archived job, not evidence of three full oracle repeats. The reference solution writes the known answer, so this checks task/verifier structure rather than model browsing performance. The result predates subsequent adapter revisions and is not a fresh validation of the migrated package.

### Review context and artifact links

- [Original benchmark implementation](https://github.com/openai/simple-evals/blob/main/browsecomp_eval.py).
- [Historical original-side fork](https://github.com/wizard1203/browsecomp-adapter/tree/ee3b0318d8d1d9d72755a4120879be65f7c07e9e): custom runner missing, as described below.
- [Historical Harbor adapter PR #1521](https://github.com/harbor-framework/harbor/pull/1521).
- [Standalone migration PR #62](https://github.com/harbor-framework/adapters/pull/62).
- [Dataset PR #226](https://github.com/harbor-framework/harbor-datasets/pull/226): open, publication pending as checked December 6, 2026.
- [HF parity PR #244](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/244): public **draft**, unmerged as checked December 6, 2026. It retains result summaries, Harbor artifacts, a separate oracle archive, and incomplete original-side artifacts. Treat raw archived configurations as sensitive; do not reuse credentials from historical logs.
- Related contributions: [Adapters PR #44](https://github.com/harbor-framework/adapters/pull/44) and its [historical Harbor PR #2355](https://github.com/harbor-framework/harbor/pull/2355). This submission independently migrates #1521; these cross-links preserve overlapping review context without claiming the other contribution's implementation or evidence.

### Historical original-side invocation: source unavailable

The former README recorded the following invocation. It is retained for provenance and **cannot currently be reproduced from the linked public fork**: its inspected main commit `ee3b0318d8d1d9d72755a4120879be65f7c07e9e` contains neither `run_browsecomp.py` nor the required Dockerfile/custom Claude Code runner.

```text
# Historical reference only; requires the missing runner and Dockerfile.
docker build -t browsecomp-adapter:test .
docker run --rm -v "$(pwd):/workspace" -w /workspace \
  -e ANTHROPIC_API_KEY -e ANTHROPIC_BASE_URL \
  -e OPENAI_API_KEY -e OPENAI_BASE_URL -e BROWSECOMP_CLAUDE_HAIKU_MODEL \
  browsecomp-adapter:test bash -lc \
  "python run_browsecomp.py --mode run-all --model claude-haiku-4-5 --grader-model gpt-5-mini --examples 30 --greedy --output-root ./output/exp_dual_30tasks"
# Other recorded output roots: exp_dual_30tasks_2nd, exp_dual_30tasks_3rd.
```

The draft archive retains three sets of arguments, per-index grading results, and experiment summaries, plus run-three `samples.before_dedup.jsonl` containing 53 records for 30 distinct indices. Canonical `samples.jsonl` and per-task original traces are absent from its current tree. Missing source, canonical samples, and duplicate-selection provenance remain reproducibility gaps.

### Harbor-side historical configuration and new runtime

The October migration configurations are archived unchanged in [historical/run_browsecomp.yaml](historical/run_browsecomp.yaml) and [historical/run_browsecomp_parity.yaml](historical/run_browsecomp_parity.yaml). They preserve the pre-separate-verifier submission context and are not current launcher configurations.

The new configuration uses separate verification, artifact transfer, private scaffold resolution, scoped credentials, the official grading template with a pinned judge, and the anti-answer-lookup notice. These are protocol changes relative to the old reports. They do not retroactively upgrade the historical results or resolve unmatched judges, missing source, failures or retry selection.

```bash
# Reference for an explicitly authorized new job; no new solver result is claimed.
# Run from the adapters repository root after generating full scaffolds.
uv run --project src/browsecomp --group runtime --group daytona browsecomp run \
  -c src/browsecomp/run_browsecomp_parity.yaml \
  --csv-path /path/to/private/browse_comp_test_set.csv \
  --env-file /path/to/private.env
```

`parity_experiment.json` keeps the April date, solver labels, three-run arrays and metric summaries unchanged. Any separate-verifier smoke check or verifier-only regrade must be labeled separately from those model results. Reuse of the historical Harbor summary must include the scored denominators 27/30/28 alongside its 30/30/30 scheduled denominators.

## Notes & Caveats

### Grader protocol `2026-12-18.v1`

The default `BROWSECOMP_GRADER_MODE=llm` uses the verbatim `GRADER_TEMPLATE` from [OpenAI simple-evals at `652c89d`](https://github.com/openai/simple-evals/blob/652c89d0ca9df547706735883097e9537d40dc47/browsecomp_eval.py), including answer extraction, numerical tolerance, ambiguity/non-equivalence criteria, reasoning and confidence. The judge is **`gpt-4.1-2025-04-14`**, with system message `You are a helpful assistant.`, temperature **0.5** and **2,048 maximum output tokens**, matching the [pinned reference configuration](https://github.com/openai/simple-evals/blob/652c89d0ca9df547706735883097e9537d40dc47/simple_evals.py). New comparisons must record and use this same judge protocol on both sides.

The parser requires the four official output fields once each, in order, with a nonempty extraction/reasoning and a confidence from 0 to 100. It requires exactly one standalone `correct: yes` or `correct: no` verdict field, never a substring such as `incorrect: yes` or a compound `correct: yes or correct: no`. It intentionally does not copy the upstream `match.group(0)` comparison bug. Missing judge credentials, exhausted API retries, invalid API payloads and malformed or ambiguous judge responses are **verifier failures**: a distinct nonzero exit and no `reward.txt`, rather than a benchmark score of zero. Missing, empty, non-regular or non-UTF-8 answer files are invalid submissions: they exit with the completed-incorrect code 10 and receive reward 0 without a judge call. File status/read failures such as permission errors and other I/O failures remain verifier errors with no reward. The LLM mode always uses the judge for nonempty valid text submissions, including exact answers; it has no silent exact-match shortcut or strict fallback.

`BROWSECOMP_GRADER_MODE=strict` explicitly opts into normalized exact matching without model calls, for correct/known-wrong plumbing checks only. Such checks are not official LLM grading or model parity. The current oracle config opts into this mode; the future parity config explicitly selects `llm` and keeps OpenAI judge credentials in `verifier.env`, separate from solver credentials.

This revision changes future grading only. It does not regrade archived answers, alter historical rewards or claim a live LLM judge validation. Offline synthetic controls test parser outcomes, request settings and verifier error handling without API calls.

### Runtime validation status

On December 6, 2026, `browsecomp/browsecomp_001` (official CSV row 0) was staged privately and checked twice using Harbor **0.28.0**, local Docker and the new separate verifier:

| Utility submission | Observed reward | Trial exception | Grading branch |
| --- | --- | --- | --- |
| Reference answer | **1.0** | None | Existing normalized exact match |
| Deliberately wrong answer | **0.0** | None | Existing strict fallback, no judge credentials |

Both `/app/answer.txt` artifacts were collected successfully and their bytes matched the intended submissions. Docker events show that each agent container was destroyed before its distinct verifier container started. The [sanitized results](validation/separate-verifier-2026-12-06/runtime-summary.json), [lifecycle events](validation/separate-verifier-2026-12-06/runtime-lifecycle.json), [source checksums](validation/separate-verifier-2026-12-06/runtime-source-code-checksums.json) and [validation notes](validation/separate-verifier-2026-12-06/runtime-provenance.md) retain the evidence without publishing the question or answer.

The first setup exposed an obsolete Compose log-mount configuration, which was removed from the source. The next setup hit the host Docker daemon's exhausted address pools. The successful check used `network_mode: bridge` overlays only in private fixture copies of both sandboxes, reusing the existing bridge without changing daemon settings or pruning unrelated networks. Production task templates do not include this host workaround. Both setup failures are retained privately.

No solver or LLM judge call was made. This checks representative artifact transfer, runtime isolation and existing strict-only grading; the LLM branch and full 1,266-task oracle were not rerun. That revision had 91 passing offline tests, including real Harbor selection/staging with execution replaced; the new grader adds separate offline regression coverage. The October migration's earlier byte comparisons describe that historical head; version 0.2 intentionally changes staging, oracle delivery, answer-source guidance and verifier isolation. Historical model metrics remain separate and unchanged. The December 6 check predates protocol `2026-12-18.v1` and is not a live validation of the revised grader.

### Answer-source policy and enforcement gap

The appended instruction permits ordinary factual research and forbids looking up benchmark questions, answer keys or task-specific published solutions. It follows Brian's #44 guidance and deliberately avoids giving the agent benchmark/source search keys.

`answer_sources.py` records policy version `2026-12-06.v1`, canonical SHA-256 metadata, source attribution, URL normalization/matching and local audit helpers. It covers the official CSV; this contribution's HF draft archive; known plaintext Harbor dataset copies/PR #226 via GitHub, raw/API/archive routes and HF; and the Tevatron, OpenResearcher and rl-rag mirror families identified in #44. The list is not exhaustive. Ordinary research sites are not blanket-blocked. For any new matched comparison, use the same instruction notice and byte-identical policy manifest on both sides, record its version/digest with each run, and verify those identifiers agree before comparing scores. This does not retroactively apply the policy to historical runs.

**No hard network denylist is enforced by this implementation.** An instruction and a saved policy manifest do not block traffic. Sandbox egress rules cannot control provider-hosted search/fetch, remote browsers or MCP services that retrieve outside the sandbox. Coverage of each active Claude tool must be verified rather than assumed. Enforceable URL denial would require a trusted gateway/provider control covering every active retrieval path, with its configuration and coverage recorded. That requirement remains a maintainer coordination item; this follow-up does not claim strict blocking is fulfilled.

For an explicitly authorized agent job, retain complete private tool/search logs and inspect the audit JSON:

```bash
uv run --project src/browsecomp browsecomp audit /path/to/private/agent-logs \
  --output /path/to/private/answer-source-audit.json
```

Point the audit at candidate logs, not the policy/source files that intentionally list indicators. Findings are review flags, not proof of copying; skipped or absent files make a scan inconclusive. A negative scan cannot rule out unseen mirrors, search snippets, omitted traces, encoded transfers, memorized answers or provider-side retrieval. Do not describe a policy digest or negative audit as proof of network enforcement.

The CLI exits `0` for no indicators found, `1` for indicators found, and `2` for an inconclusive scan. Inspect the JSON's coverage and limitations as well as its exit status.

### Historical submissions and regrading limits

The selected 3×30 archives contain no standalone `answer.txt` files. There are 85 verifier logs/rewards/trajectories: 64 logs record a nonempty observed answer, 21 explicitly report a missing answer file, and five infrastructure cases lack verifier/trajectory evidence. Exact extraction fidelity has not been validated, so 64 is a candidate reconstruction count, not a claim of recovered canonical files or completed regrading. Run two also contains extra attempts outside its selected 30; do not silently substitute them. Regrading an observed submission can test verifier behavior without a solver rerun, but cannot repair the historical solver/judge/prompt/retry asymmetries.

### Publication and parity prerequisites

The [December 17 review](https://github.com/harbor-framework/adapters/pull/62#pullrequestreview-6387801512) identifies the following unresolved artifact requirements:

- **Dataset #226:** its historical `4853ece` export predates the new scaffold/runtime and separate verifier. Regenerate content-free scaffolds only after the grader changes and package convergence with #44 are agreed; do not republish decrypted task trees.
- **Reference runner:** the linked original-side fork lacks `run_browsecomp.py` and its Dockerfile. A future comparison needs an inspectable, commit-pinned reference runner, dependencies and symmetric solver/judge settings before execution.
- **HF #244:** the historical draft lacks canonical original `samples.jsonl` and per-task traces. Recover and publish authentic sanitized artifacts if available; do not synthesize them or mark the record complete.
- **Ownership and policy:** maintainers still need to settle the shared `src/browsecomp/` package with #44 and the answer-source enforcement requirement. This PR remains independent and claims none of #44's results.

No new paid parity run, dataset upload or historical replay is performed by this grader fix. A new parity plan must be coordinated once these prerequisites and the matched judge/source policy are resolved.

### Other limitations

- **Scope and coordination:** retain review continuity across #1521/#62 and Brian's #2355/#44. Sharing checksum and private-staging helpers does not settle package consolidation or attribute the related contribution's results to this one. Dataset registration remains a separate maintainer decision.
- **Historical grader semantics:** old results used an exact-match shortcut, a concise yes/no judge and error-to-zero behavior. Protocol `2026-12-18.v1` fixes these for future jobs; historical arrays are not retroactively corrected or certified.
- **Credentials:** the default oracle configuration explicitly selects strict mode and needs no judge key. LLM grading requires `OPENAI_API_KEY` in `verifier.env`; `OPENAI_BASE_URL` defaults to `https://api.openai.com/v1`. The future parity config maps a separate `BROWSECOMP_JUDGE_API_KEY` variable. Solver credentials stay in `agents[].env`; the revised grader does not select an Anthropic judge based on solver credentials.
- **Sensitive artifacts:** new runs retain answer artifacts for possible verifier-only replay. Keep them, decrypted instructions, grader inputs, sessions and logs private. Existing public draft configurations require sanitization; do not reuse their credentials or copy raw archives into this repository.
- **Historical provenance and cost:** old jobs used `datasets/browsecomp/BrowseComp` and do not identify a complete source/runtime manifest. Historical API/cloud costs remain unknown. The current pinned dataset checksum is not retroactive evidence of an old run's exact inputs.


## Installation / Prerequisites

Use Python 3.12+ and `uv`. Each adapter is an independent package. Runtime execution uses the exactly pinned Harbor 0.28.0 from the `runtime` dependency group:

```bash
cd src/browsecomp
uv sync --group runtime --locked
uv run browsecomp --help
uv run --group runtime browsecomp run --help
```

Exporting public scaffolds requires no CSV or network call. Runtime resolution requires the pinned official CSV, either private/offline or downloaded by the trusted host. A Harbor run requires Docker or the configured environment provider. Solver calls and all LLM-mode judge calls require their separately scoped credentials. The default exact-answer oracle check needs no model key.

## Troubleshooting

- **Launcher guard or unresolved placeholders:** use `browsecomp run -c ...` with the runtime group. Do not execute public scaffolds directly through plain Harbor or override the guard manually.
- **CSV rejected:** both local and downloaded inputs must match the official checksum, required columns and 1,266-row count. There is no unverified-input mode.
- **Task path mismatch:** generate fresh `datasets/browsecomp-scaffolds` from the repository root; historical nested/decrypted datasets are not valid public scaffold input.
- **Harbor version error:** install the locked `runtime` group; a different global Harbor executable does not satisfy the launcher's 0.28.0 check.
- **Verifier error with no reward:** check the private verifier logs, OpenAI judge credentials, response validity and API availability. LLM mode does not turn judge failures into incorrect answers. Select `BROWSECOMP_GRADER_MODE=strict` only for an explicitly labeled API-free plumbing check.
- **Audit findings or incomplete scan:** inspect the report and retained private logs. Exit success or a negative scan alone is not evidence that answer-source traffic was blocked.
- **Original reproduction command fails:** the historical fork snapshot lacks the custom runner/Dockerfile; its recorded command is provenance rather than a working installation procedure.

## Citation

```bibtex
@misc{openai_browsecomp_2025,
  title = {BrowseComp: a benchmark for browsing agents},
  author = {OpenAI},
  year = {2025},
  url = {https://openai.com/index/browsecomp/}
}
```

## Authors & Contributions

Adapter contribution: [Zhenheng Tang](mailto:coolzhtang@gmail.com), preserved from [Harbor PR #1521](https://github.com/harbor-framework/harbor/pull/1521).

Original BrowseComp authors: Jason Wei, Zhiqing Sun, Spencer Papay, Scott McKinney, Jeffrey Han, Isa Fulford, Hyung Won Chung, Alex Tachard Passos, William Fedus, and Mia Glaese.

The checksum-first selected-record loader, private scaffold/runtime staging approach and generic anti-answer-lookup notice follow [Zhengyang Guo (Brian, @JoyboyBrian)'s #44](https://github.com/harbor-framework/adapters/pull/44), pinned at `eab4f47041f7977126683d632f6fdcfd86f8765f`. OpenAI simple-evals key derivation/decryption code retains its MIT notice. This acknowledgment covers those helpers and guidance, not the related submission's full implementation or results.

Submit adapter issues and pull requests to [harbor-framework/adapters](https://github.com/harbor-framework/adapters). Cross-link related work when coordinating review.

API inference compute for the historical parity tests was generously supported by [2077AI](https://www.2077ai.com/).
