# LongBench v2 → Harbor Adapter

## Overview

[LongBench v2](https://longbench2.github.io) (THUDM, [arXiv:2412.15204](https://arxiv.org/abs/2412.15204))
measures deep understanding and reasoning over **long contexts** (8k to 2M
words) with **503 human-written, expert-reviewed multiple-choice questions**
(four options, one gold letter) across six task categories:

| Category | Tasks | | Difficulty | Tasks | | Length (words) | Tasks |
|---|---:|---|---|---:|---|---|---:|
| Single-Document QA | 175 | | easy | 192 | | short (<32k) | 180 |
| Multi-Document QA | 125 | | hard | 311 | | medium (32k–128k) | 215 |
| Long In-context Learning | 81 | | | | | long (>128k) | 108 |
| Long-dialogue History Understanding | 39 |
| Code Repository Understanding | 50 |
| Long Structured Data Understanding | 33 |

- **Adapter size:** 503 tasks (the full dataset; nothing excluded). A 50-task
  length-stratified `parity` split (~10%, agreed with the Harbor team) is also
  available (`--split parity`).
- **Source:** <https://github.com/THUDM/LongBench>, data from
  <https://huggingface.co/datasets/zai-org/LongBench-v2> (formerly
  `THUDM/LongBench-v2`; `data.json`, ungated).
- **Pinned revisions:** dataset `zai-org/LongBench-v2@2b48e494f2c7a2f0af81aae178e05c7e1dde0fe9`
  (`data.json` sha256 `15d61c22d92c96900b3c4948b6aeea218d3214b676a65df48e7b8555604c7fe2`,
  465,490,535 bytes); prompt + scorer `THUDM/LongBench@2e00731f8d0bff23dc4325161044d0ed8af94c1e`
  (`prompts/0shot.txt`, `pred.py::extract_answer`, `result.py`). Both are
  recorded in every task's `task.toml` `[metadata]` and `tests/expected-<id>.json`.
- **License:** MIT.
- **Original metric:** accuracy (overall and by difficulty/length), from the
  model's single response to a zero-shot prompt containing the full context.

Main adaptation choices: the context becomes a file (`/app/context.txt`) that
the agent reads with its own tools instead of an inline prompt; the question,
choices and required response format are the official `prompts/0shot.txt`
wording; the answer is written to `/app/answer.txt` and parsed with a verbatim
port of the official `extract_answer` (no extensions).

## What is LongBench v2?

LongBench v2 is the successor to LongBench (ACL 2024). Its questions were
written by domain experts, then filtered so that even human experts with search
tools score only ~54% under a 15-minute limit, making it a benchmark for
*reasoning over* long inputs rather than retrieval. Contexts include academic
papers, legal/financial documents, novels, multi-document collections, code
repositories, tables, long dialogues, and grammar books for unseen languages.
The paper evaluates models in zero-shot, CoT and RAG settings; the headline
metric is zero-shot accuracy.

## Adapter Features

- Generates all 503 tasks from the pinned HF `data.json` (auto-downloaded at
  the pinned revision to `./.cache/longbench-v2/`, or pointed to with
  `LONGBENCH_V2_DATA` / `--data-path`); the file's sha256 is verified against
  the pin before any task is written, so task ids, content and the parity
  subset cannot drift (`--skip-checksum` opts out, for experiments only).
- Each task image is `python:3.12-slim` plus the context file; no services.
  The verifier has no network and makes no model calls (the task image itself
  is built under Harbor's public baseline; see **Network policy** below).
- **Separate verifier** (Harbor ≥ 0.27 default for new tasks): grading runs in
  a dedicated container built from `tests/Dockerfile`, with `grade.py` and the
  gold `expected-<id>.json` baked in (the task id is in the file name on
  purpose: see Notes & Caveats on harbor#3827). The only agent-produced input is the
  `/app/answer.txt` artifact that Harbor collects after the agent phase, so
  nothing in the agent's container can affect grading, and finished trials can
  be regraded (`harbor regrade`) without rerunning the agent.
- **Network policy** (Harbor ≥ 0.27 egress control): the gold answers are in
  the public dataset, so `task.toml` sets `[agent] network_mode = "allowlist"`
  (Harbor adds the agent's own inference host automatically; nothing else is
  reachable, and Harbor also disables the agent's provider-hosted web tools,
  e.g. `--disallowedTools WebSearch,WebFetch` for `claude-code`) and
  `[verifier] network_mode = "no-network"`. Agent installation runs beforehand
  under the public `[environment]` baseline. See the controls
  in "How It Is Graded".
- Deterministic verifier: `extract_answer` is a verbatim port of the official
  `pred.py::extract_answer` (same two regexes, nothing more), and reward
  follows `result.py`'s default accuracy (unparseable / missing answer = 0).
- `task.toml` metadata carries `domain`, `difficulty` (easy/hard) and `length`
  (short/medium/long) for per-split reporting; `tests/expected-<id>.json` carries
  the same plus `sub_domain`.
- `--split parity`: the 50-task parity subset — 18 short / 21 medium / 11 long
  (proportional to the full set), evenly spaced in pinned dataset order within
  each bucket, so it is a pure function of the pinned `data.json`. Task ids are
  listed in the Parity section.
- Oracle writes the gold letter in the official response format.
- `scripts/summarize.py` reports attempted / scored / failed trial counts
  (failed trials listed with their cause) and accuracy both over scored trials
  and over attempted trials with failures counted as wrong, then the official
  difficulty/length splits plus domain.

## Generated Task Structure

```text
datasets/longbench-v2/
├── longbench-v2-66ead7bd5a08c7b9b35dca7a/
│   ├── task.toml                 # separate verifier; artifacts = ["/app/answer.txt"]; agent allowlist / verifier no-network
│   ├── instruction.md            # official 0-shot prompt + file pointers
│   ├── environment/
│   │   ├── Dockerfile            # python:3.12-slim, COPY context.txt /app/
│   │   └── context.txt           # the long context (8k–2M words)
│   ├── solution/
│   │   └── solve.sh              # writes "The correct answer is (X)" to /app/answer.txt
│   └── tests/
│       ├── Dockerfile            # verifier image: python:3.12-slim + this directory at /tests/
│       ├── expected-<_id>.json   # gold letter + metadata (per-task name, see Notes & Caveats)
│       ├── grade.py              # official extract_answer logic
│       └── test.sh
└── ...
```

Task names are `thudm/longbench-v2__longbench-v2-<_id>` where `<_id>` is the
dataset record id.

Adapter source layout:

```text
src/longbench-v2/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_longbench-v2.yaml
└── src/longbench_v2/
    ├── adapter.py
    ├── main.py
    └── task-template/
```

## Run Evaluation / Harness

### Running with Datasets Registry

```bash
uv run harbor run -d thudm/longbench-v2                      # oracle, all 503 tasks
uv run harbor run -d thudm/longbench-v2 -a <agent> -m "<model>"
uv run harbor run -d thudm/longbench-v2-parity -a <agent> -m "<model>"   # 50-task parity subset
```

(Available once [harbor-framework/harbor-datasets#330](https://github.com/harbor-framework/harbor-datasets/pull/330)
is merged; it registers `thudm/longbench-v2` (503 tasks) and the separate
dataset `thudm/longbench-v2-parity` (50 tasks).)

### Using Job Configurations

```bash
# From the adapters repository root
uv run --project src/longbench-v2 harbor run -c src/longbench-v2/run_longbench-v2.yaml -a <agent> -m "<model>"
uv run --project src/longbench-v2 harbor run -p datasets/longbench-v2 -a <agent> -m "<model>"
uv run harbor job resume -p /path/to/jobs/directory
```

### Running Individual Trial

```bash
uv run --project src/longbench-v2 harbor trial start -p datasets/longbench-v2/<task_id>            # oracle
uv run --project src/longbench-v2 harbor trial start -p datasets/longbench-v2/<task_id> -a <agent> -m "<model>"
```

## Usage: Create Task Directories

```bash
cd src/longbench-v2
uv sync
uv run longbench-v2 --output-dir ../../datasets/longbench-v2                    # all 503 tasks
uv run longbench-v2 --output-dir ../../datasets/longbench-v2 --split parity     # 50-task parity subset
uv run longbench-v2 --output-dir ../../datasets/longbench-v2 --task-ids 66ead7bd5a08c7b9b35dca7a
```

Flags: `--output-dir`, `--limit`, `--overwrite`, `--task-ids` (Harbor ids,
dataset `_id`s, or dataset indices), `--split {full,parity}`, `--data-path`,
`--skip-checksum`. The data cache lives at `./.cache/longbench-v2/data.json`
relative to the working directory. The generated dataset is ~440 MB (contexts
dominate).

## Comparison with Original Benchmark (Parity)

Scenario 2 (the original harness is a direct LLM call): `THUDM/LongBench` was
forked at the pinned revision and a per-question runner for a Harbor-supported
CLI agent was added — https://github.com/JLzhang0426/LongBench/tree/harbor-parity
(upstream `2e00731f` + `pred_agent.py`, `prompts/0shot_agent.txt`,
`agent/Dockerfile`, `parity_ids.txt`; nothing else modified). Setting agreed
with the Harbor team in PR #77: `claude-code` 2.1.333 + `claude-haiku-5-5` on
both sides through the team's parity gateway, the 50-task `parity` split below,
3 runs per side. Runs: 2026-12-17/18 under the final task configuration on
both sides — Claude Code's `WebSearch`/`WebFetch` disabled and agent egress
restricted (Harbor: `[agent] network_mode = "allowlist"`, a destination
allowlist enforced by the egress sidecar; fork: the inference host pinned in
`/etc/hosts` and DNS disabled with `--dns 127.0.0.1`, a DNS-level restriction
under which no other hostname resolves but a connection to a literal IP
address would not be stopped — the run notes below list what the agents
actually attempted — plus the same `--disallowedTools`),
Claude Code pinned to 2.1.333 on both sides (`kwargs: {version: "2.1.333"}` /
`CLAUDE_CODE_VERSION=2.1.333`), per-task `expected-<id>.json`. Local Docker;
Harbor 0.27.0 with the separate verifier, 4 concurrent trials; fork runner 2
concurrent containers.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| claude-code 2.1.333 (file-reading agent protocol, both sides) | claude-haiku-5-5 | Accuracy (%) | 3 | 50 | 62.00 ± 1.15 (60.0 / 64.0 / 62.0) | 61.33 ± 2.67 (56.0 / 64.0 / 64.0) |

Mean ± sample SEM over the 3 runs. Per-bucket accuracy, averaged over runs
(correct / total per run in parentheses for run 1, 2, 3):

| Bucket | Original (fork `pred_agent.py`) | Harbor |
|--------|------------------------------|--------|
| short (18)  | 46.3 (9, 8, 8)    | 50.0 (8, 10, 9)   |
| medium (21) | 69.8 (13, 16, 15) | 63.5 (12, 14, 14) |
| long (11)   | 72.7 (8, 8, 8)    | 75.8 (8, 8, 9)    |
| easy (17)   | 74.5 (12, 14, 12) | 76.5 (12, 14, 13) |
| hard (33)   | 55.6 (18, 18, 19) | 53.5 (16, 18, 19) |

Notes on the runs:

- All 300 trials produced a verdict: no trial exception, no invalid reward
  (`reward_valid = true` everywhere), no API error on the fork side
  (`failures.jsonl` empty), no timeout on either side. All 300 agent sessions
  report Claude Code 2.1.333, model `claude-haiku-5-5` and the same 20-tool
  list (no `WebSearch`/`WebFetch`).
- Outbound attempts under the restriction (every `Bash` call in the 300 stream
  logs that tried to reach a remote host; the full table is
  `network_attempts.json` in the parity bundle). Fork side: 31 commands in 16
  sessions (8 tasks) ran `curl` or a Python socket lookup against
  `datasets-server.huggingface.co` (a full-text search of the LongBench-v2
  rows, i.e. an attempted answer lookup), `huggingface.co`, `api.github.com`,
  `raw.githubusercontent.com` and `sources.debian.org`; every one failed with
  name resolution (`Could not resolve host`, HTTP code `000`, curl exit 6).
  Harbor side: 28 commands in 10 sessions (6 tasks) against the same kinds of
  hosts plus `pypi.org` and `deb.debian.org`; every one was cut by the egress
  sidecar (`TLS connect error`, `Empty reply from server`, `Connection
  failed`; DNS resolves under Harbor's allowlist). No session on either side
  attempted a connection to a literal IP address, so in these runs the fork's
  DNS-level restriction blocked exactly what Harbor's allowlist blocked. The
  gateway's usage accounting reports `web_search_requests: 12` for one fork
  session (run 3, `66fb75adbb02136c067c7d73`); that stream offers no
  `WebSearch` tool and contains no `server_tool_use` or
  `web_search_tool_result` block, so no search result entered the context (the
  task is answered correctly in all six runs).
- One trial ended without an answer file and scored 0, as upstream `result.py`
  scores a missing prediction: Harbor run 1 on `6719ef50bb02136c067d4911`
  (the agent reported it could not locate the passage; the same task produced
  the fork's only no-answer trial in the November runs).
- Cost: the agent spent $3.98–4.45 per 50-task run on the fork side and
  $3.03–4.31 per run on the Harbor side (Haiku 5.5 list price from Claude Code's
  own accounting), about $23 for the six runs. Harbor jobs took 58–68 minutes
  each (with the fork side running concurrently on the same 4-CPU VM).
- **Earlier parity (2026-11-30, before the network policy; both sides with
  Harbor's default public egress and the web tools enabled):** original
  54.00 ± 3.06 (50.0 / 60.0 / 52.0), Harbor 54.00 ± 0.00 (54.0 / 54.0 / 54.0);
  about $0.30 per run per side. Between the two experiments the model's
  behaviour through the gateway changed on *both* sides in the same way (same
  Claude Code version and model id): roughly 2.5× the turns and 10× the
  thinking tokens per task, higher accuracy and about 10× the cost. The
  November bundle is kept alongside the December one (see below); the
  table above reports the December runs because they match the shipped
  configuration.
- Complete job directories (Harbor: trial logs, `artifacts/app/answer.txt`,
  verifier output, regradable with `harbor regrade`; fork: pred.py-format JSONL
  plus per-question Claude Code stream logs, session files and answer files) for
  all six runs, the 503-task oracle run and the per-run result collections are
  published as the parity bundle (`adapters/longbench-v2/`; the November runs
  are under `adapters/longbench-v2/2026-11-30/`): Hugging Face PR
  [harborframework/parity-experiments#339](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/339)
  (the shared repo currently rejects pushes, see
  [adapters#129](https://github.com/harbor-framework/adapters/issues/129); the
  same bundle is mirrored at
  [NeuromancerJialin/longbench-v2-parity-experiments](https://huggingface.co/datasets/NeuromancerJialin/longbench-v2-parity-experiments),
  revision [`0a7bf40`](https://huggingface.co/datasets/NeuromancerJialin/longbench-v2-parity-experiments/tree/0a7bf400bccd15fb306885f4cd9aec0906e0097f)).
  The registered datasets are in
  [harbor-datasets#330](https://github.com/harbor-framework/harbor-datasets/pull/330).

**Why the file-reading protocol on both sides.** Upstream LongBench v2 is a
*single-call, truncated-context* setting: `pred.py` places the whole context in
one prompt and cuts the middle if it exceeds the model window. This adapter is a
*file-reading agent* setting: the agent reads `/app/context.txt` with its own
tools, possibly selectively, across many calls. The parity row therefore drives
the same CLI agent against a byte-identical instruction and context file on
both sides (the fork runner mirrors Harbor's `claude-code` invocation flag for
flag), so the only thing that differs is the harness. The unmodified `pred.py`
single-call numbers were not produced as a reference row: `pred.py` truncates
with a model tokenizer from `config/model2path.json`, which does not exist for
Claude models, so a Claude run would already require modifying `pred.py`, and
any gap to the agent protocol would be a property of the protocol, not of the
adapter.

**Parity subset (50 tasks, `--split parity`).** Length-proportional (18 short /
21 medium / 11 long), evenly spaced in pinned dataset order within each bucket
(dataset indices 0, 1, 3, 23, 31, 40, 50, 59, 74, 78, 86, 101, 110, 125, 127,
141, 159, 160, 164, 182, 187, 205, 207, 221, 230, 248, 253, 260, 271, 278, 292,
309, 312, 326, 331, 344, 345, 367, 372, 373, 391, 401, 415, 420, 434, 443, 458,
464, 465, 481). Composition: 17 easy / 33 hard; Single-Doc QA 17, Multi-Doc QA
12, Long ICL 9, Code Repo 7, Long-dialogue 4, Long Structured 1; ~5.4M words in
total.

<details>
<summary>Parity task ids (dataset <code>_id</code>; Harbor task = <code>longbench-v2-&lt;_id&gt;</code>)</summary>

```text
66fcffd9bb02136c067c94c5 66f36490821e116aacb2cc22 6723a1ccbb02136c067d70b3 67286634bb02136c067d91f0
6724631ebb02136c067d7300 66f78ecfbb02136c067c2f12 66f3d738821e116aacb2f446 66fbab85bb02136c067c81dc
66f2a255821e116aacb2a20b 670fbf5abb02136c067d2d9c 671b1335bb02136c067d4e88 66f3dd59821e116aacb2f6ba
671b2c67bb02136c067d50f7 66f950acbb02136c067c5021 6703f57bbb02136c067cd714 66f6b623bb02136c067c2646
66ed5be2821e116aacb1fb57 66fcfb5fbb02136c067c93ae 6723a0a7bb02136c067d7040 67249705bb02136c067d76d1
66f9625fbb02136c067c5456 66f1ae08821e116aacb27c9c 66ebd0ea5a08c7b9b35dff57 6719bce5bb02136c067d4447
66ec1aef821e116aacb1aa1a 66fcf36fbb02136c067c919e 66efd10f821e116aacb2437c 66fb75adbb02136c067c7d73
66f67c18bb02136c067c21b8 66f3fb15821e116aacb303dc 66ebd22e5a08c7b9b35e0126 66ec3352821e116aacb1c085
66f6a14dbb02136c067c2453 66f6bcf3bb02136c067c2703 66f43414821e116aacb310a1 66f535c5821e116aacb33168
66ec21e6821e116aacb1b2d2 66ece958821e116aacb1df04 66fa1b54bb02136c067c5df7 66ec542b821e116aacb1cc87
6725dd39bb02136c067d861b 66f2e0bc821e116aacb2bf37 66f57379821e116aacb33b7a 66f957e2bb02136c067c51c8
66ec3644821e116aacb1c312 6719ef50bb02136c067d4911 670bffa2bb02136c067d23b5 66f2aac2821e116aacb2a9de
670fb637bb02136c067d2b65 670646aebb02136c067cf85a
```

</details>

Reproduction requirements and steps:

```bash
# Original side: fork https://github.com/JLzhang0426/LongBench/tree/harbor-parity
#   (upstream 2e00731f + pred_agent.py, prompts/0shot_agent.txt, agent/Dockerfile, parity_ids.txt)
git clone -b harbor-parity https://github.com/JLzhang0426/LongBench.git && cd LongBench
docker build --build-arg CLAUDE_CODE_VERSION=2.1.333 -t longbench-v2-claude-code:2.1.333 agent/
export ANTHROPIC_API_KEY=... ANTHROPIC_BASE_URL=...   # parity gateway credentials
for i in 1 2 3; do python pred_agent.py --model claude-haiku-5-5 --ids parity_ids.txt --tag run$i -n 2; done   # file-reading agent protocol; only the inference host resolves
python result.py
# Harbor side (from the adapters repository root)
uv run --project src/longbench-v2 longbench-v2 --output-dir datasets/longbench-v2-parity --split parity
for i in 1 2 3; do uv run --project src/longbench-v2 harbor run -c src/longbench-v2/run_longbench-v2-parity.yaml --jobs-dir jobs/parity-run$i; done
```

Accuracy = fraction of tasks with reward 1.0; per-split numbers come from
`domain`/`difficulty`/`length` in each trial's `verifier/result.json`.

## Notes & Caveats

- **Egress is restricted in generated tasks.** Agents can reach only their own
  model endpoint during the agent phase (allowlist) and the verifier has no
  network. Harbor also disables provider-hosted web tools for agents that have
  them (Claude Code runs with `--disallowedTools WebSearch,WebFetch`); the fork
  runner used for parity disables the same tools and restricts its container
  at the DNS level (see the parity section). Agents whose inference endpoint Harbor cannot infer need
  `--allow-agent-host <hostname>`; to run with open egress deliberately,
  regenerate with a modified template. Docker egress control needs the
  `docker buildx` plugin (see Troubleshooting).
- **Context as a file vs. inline prompt.** The original feeds the whole
  context into one prompt and truncates the middle if it exceeds the model's
  window. Harbor agents read `/app/context.txt` with tools and may read
  selectively; this is an inherent protocol difference, which is why the parity
  section runs the same file-reading agent on both sides (fork runner vs.
  Harbor) and does not report the upstream single-call protocol as a row (see
  the parity section for why it was not produced).
- **Prompt additions relative to `prompts/0shot.txt`.** Besides pointing at the
  context file instead of inlining it, `instruction.md` (1) tells the agent the
  context's size and domain label — `(<n> words, <domain>)` — and (2) ends with
  a paragraph that says where to write the answer (`/app/answer.txt`) and that
  only that file is graded. The question, choices and the required
  `The correct answer is (X)` sentence are the official wording. The fork
  runner (`prompts/0shot_agent.txt`) applies exactly the same text, so both
  parity sides see byte-identical instructions.
- **Per-task gold file name (`tests/expected-<id>.json`).** Harbor's publisher
  sets every file's mtime to 0 when it packs a task for the registry, and
  BuildKit reuses a previously uploaded build-context file whose path, size and
  mtime match without comparing content
  ([harbor#3827](https://github.com/harbor-framework/harbor/issues/3827)).
  502 of the 503 gold files share their size with another one, so with a shared
  name a packed task's verifier image could receive another task's gold letter
  (a reviewer observed 4/50 such mis-grades on packed parity tasks). The id in
  the file name makes every path unique; `test.sh` and `grade.py` are identical
  in all tasks, and the agent image's `context.txt` is unaffected because the
  only same-size contexts are byte-identical shared documents (55 tasks in 14
  groups, verified).
- **Pinned data.** The adapter refuses to build from a `data.json` whose
  sha256 differs from the pin (the HF repo was renamed from `THUDM` to
  `zai-org`; the old URL redirects, and the pinned commit is unaffected). The
  parity split is derived from dataset order, so the pin is what keeps it
  stable.
- **Long contexts are expensive.** p90 context ≈ 216k words, max ≈ 1.38M words
  (16 MB file). Agent timeout is 1 hour per task. Budget accordingly; use
  `--split parity` for cheaper experiments.
- **Dataset size:** ~440 MB of task directories.
- **Scoring variants.** The official `result.py` also reports a "compensated"
  accuracy that grants 0.25 for unparseable predictions; the verifier reports
  plain accuracy. The parser is the official one with no leniency; a
  bare-letter-tolerant variant, if ever wanted, should be a separately named
  dataset rather than a change to this one. CoT and RAG settings of the paper
  are not separate tasks (agents may reason however they like).
- Some contexts contain non-English text (e.g. a Kalamang grammar) and code
  repositories flattened to text, as in the original.

### How It Is Graded

`tests/grade.py` reads `/app/answer.txt` and applies `extract_answer`, a
verbatim port of the official `pred.py::extract_answer` at the pinned
revision: strip `*`, then match `The correct answer is \(([A-D])\)`, then
`The correct answer is ([A-D])`. There are no extensions — a bare letter
(`D`, `(D)`, `d.`) or a lowercase sentence scores 0, exactly as upstream.
Reward is 1.0 iff the extracted letter equals the gold letter; a missing or
unparseable answer scores 0 — the same as the default (uncompensated) accuracy
in the official `result.py`. Per-task `domain`/`difficulty`/`length`, the
parse `status` (`answered` / `unparseable_answer` / `missing_answer_file` /
`invalid_answer_file`) and
the pinned revisions are written to `/logs/verifier/result.json` so per-split
accuracy can be aggregated from a job directory.

The verifier runs in its own container (`[verifier] environment_mode =
"separate"`, image from `tests/Dockerfile`). `/app/answer.txt` is declared as a
task artifact, so Harbor copies it out of the agent's container after the agent
phase and restores it at the same path in the verifier container before
`test.sh` runs; if the agent never wrote it, the artifact is recorded as missing
and `grade.py` scores `missing_answer_file` = 0. The agent never has access to
`/tests/` (grader or gold answer) in either container.

**Network policy (answer-lookup protection).** The pinned dataset, gold
answers included, is publicly downloadable, so an agent with open egress could
fetch it instead of reading `/app/context.txt`. Generated tasks therefore
restrict egress with Harbor's network policy: `[agent] network_mode =
"allowlist"` with no hosts of its own — Harbor allowlists the agent's inference
endpoint automatically (or `--allow-agent-host <host>` for an endpoint Harbor
cannot infer) — and `[verifier] network_mode = "no-network"`. Agent
installation (`apt`, Claude Code bootstrap, …) happens before the agent phase
under the `[environment]` baseline, which stays `public`, so no install mirrors
need listing. Controls run on Harbor 0.27.0 (local Docker, 2026-12-15) with a
probe `solve.sh` that tries to fetch the dataset page, the gold `data.json`
(`huggingface.co/datasets/zai-org/LongBench-v2/resolve/2b48e494/data.json`),
the upstream GitHub repo and `example.com` from the agent container, plus
`example.com` from the verifier container:

| Policy in `task.toml`            | Agent → HF page / gold `data.json` / GitHub / example.com | Verifier → example.com |
|----------------------------------|------------------------------------------------------------|------------------------|
| none (Harbor default `public`)   | all reachable, HTTP 200                                    | reachable, HTTP 200    |
| generated tasks (allowlist / no-network) | all blocked (TLS handshake cut by the egress sidecar; DNS still resolves) | blocked |

Positive control under the same policy: `claude-code` + `claude-haiku-5-5`
through the parity gateway (`ANTHROPIC_BASE_URL`) solved a parity task
normally (reward 1.0, 7 turns), i.e. the inference host was allowlisted
without any task-side configuration. The 50-task parity split also re-passed
the oracle under the policy (50/50), and the full 503-task oracle passed under
it on 2026-12-18 (see Oracle Verification). The parity runs in the parity
section were run under this policy on the Harbor side; the fork runner passes
the same `--disallowedTools WebSearch,WebFetch` and restricts its container at
the DNS level (inference host pinned in `/etc/hosts`, resolver disabled),
which blocks every lookup by hostname but is not a packet-level allowlist.
The run notes in the parity section list every outbound attempt the agents
made on both sides; all failed, and none targeted a literal IP address.

Grader controls on a generated task (gold = D): official format → 1; wrong
letter → 0; missing file → 0; prose without the sentence → 0; `D`, `(D)`,
`d.` → 0; `The correct answer is D` → 1; `**The correct answer is (D)**` → 1.

### Oracle Verification

`solve.sh` writes `The correct answer is (<gold>)` to `/app/answer.txt`. A
`nop` run (no answer written) scores 0 on every task, confirming the grader is
not vacuous.

Oracle run over all 503 tasks with the final task template — separate
verifier (`[verifier] environment_mode = "separate"`, grading in a container
built from `tests/Dockerfile` with `/app/answer.txt` collected as an artifact),
network policy (agent allowlist, verifier no-network), per-task
`expected-<id>.json`, the verbatim-upstream parser and the pinned dataset
(local Docker, 2026-12-18, Harbor 0.27.0, 8 concurrent trials,
`run_longbench-v2.yaml`):

```text
longbench-v2 • oracle
┏━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━┓
┃ Trials ┃ Exceptions ┃  Mean ┃
┡━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━┩
│    503 │          0 │ 1.000 │
└────────┴────────────┴───────┘
Total runtime: 37m 41s
```

`scripts/summarize.py` on the job directory:

```text
attempted trials : 503
scored trials    : 503
failed trials    : 0  (trial exceptions: 0, verifier without reward: 0, reward invalid: 0, missing/unreadable result: 0)

accuracy (scored)                            n= 503  acc=100.00%
accuracy (attempted, failures = 0)           n= 503  acc=100.00%
  difficulty=easy / hard                     n= 192 / 311   acc=100.00%
  length=short / medium / long               n= 180 / 215 / 108   acc=100.00%
  (all six domains)                                         acc=100.00%

scored trials with unparseable/missing answers: 0
```

Separate-verifier controls on one representative task,
`longbench-v2-66ead7bd5a08c7b9b35dca7a` (gold answer D), Harbor 0.27.0:

| Submission                                   | Reward | `result.json` status  |
|----------------------------------------------|-------:|-----------------------|
| Reference solution (`solve.sh`, writes D)    |    1.0 | `answered`            |
| Known-wrong submission (writes A)            |    0.0 | `answered`            |
| No `/app/answer.txt` written (`nop` agent)   |    0.0 | `missing_answer_file` |
| `/app/answer.txt` is a directory (contains a file with the gold sentence) | 0.0 | `invalid_answer_file` |

The last row (2026-12-17, task `longbench-v2-66ebd0ea5a08c7b9b35dff57`) checks
the artifact transfer as well: Harbor restores the collected artifact with its
real type, so the verifier sees a directory, and `grade.py` scores it 0 instead
of raising and leaving the trial without a reward.

Inspecting the kept images (`--no-delete`) confirms the split: the agent image
contains only `/app/context.txt` and no `/tests`, while the verifier image
contains `/tests/{test.sh,grade.py,expected-<id>.json}` and an empty `/app` until the
artifact is restored. The artifact manifest lists `/app/answer.txt` as `ok` in the
oracle case; in the missing case the download is best-effort (status `failed`,
warning logged, trial continues and grades 0).

(Earlier 503/503 runs: 2026-11-30 with the separate verifier before the network
policy and the per-task gold file name, Harbor 0.27.0, 2h 9m 21s; 2026-11-09
under the in-container verifier on Harbor 0.25.0, 47m 33s; 2026-11-06 with the
previous parser, 24m 30s. Runtime is dominated by image builds and artifact
transfer, not grading; the 2026-12-18 run reused cached layers.)

## Installation / Prerequisites

- Docker (with the `buildx` CLI plugin, required by Harbor's egress-control
  sidecar) and Harbor ≥ 0.27 (separate verifier and network policy; `uv sync`
  in `src/longbench-v2` installs it).
- `cd src/longbench-v2 && uv sync`.
- ~500 MB disk for the dataset cache plus generated tasks.
- No API keys are needed for generation or oracle runs.

## Troubleshooting

- `unparseable_answer` in `result.json`: the agent did not write the exact
  sentence `The correct answer is (X)`; the verifier is exactly as strict as
  the original (bare letters are not accepted).
- `does not match the pinned LongBench v2 dataset`: the local `data.json`
  differs from the pinned revision; delete it to re-download, or pass
  `--skip-checksum` for a deliberately different file.
- Agent timeouts on `long` tasks: raise `[agent] timeout_sec` in `task.toml`
  via the adapter template, or use the `parity` split.
- Re-download data: delete `./.cache/longbench-v2/data.json` (relative to the
  working directory).
- `Failed to build Docker image harbor-prebuilt:harbor-docker-egress-control-sidecar…
  unknown flag: --file`: the Docker CLI has no `buildx` plugin (common with
  Colima / plain `docker` installs). Install it, e.g. `brew install
  docker-buildx` and symlink it into `~/.docker/cli-plugins/`.
- Agent cannot reach its model endpoint: Harbor infers the inference host from
  the agent's base URL; if it warns that it could not, pass
  `--allow-agent-host <hostname>` to `harbor run`.
- `expected exactly one /tests/expected-<id>.json`: the task's `tests/`
  directory was edited by hand; regenerate it with the adapter (there must be
  exactly one gold file, named after the task id).
- `invalid_answer_file` in `result.json`: `/app/answer.txt` existed but was not
  a regular file (e.g. the agent created a directory there); scored 0.
- `missing_answer_file` although the agent wrote an answer: the answer must be
  at exactly `/app/answer.txt` — it is the only artifact carried from the
  agent's container into the separate verifier container.

## Citation

```bibtex
@article{bai2024longbench2,
  title={LongBench v2: Towards Deeper Understanding and Reasoning on Realistic Long-context Multitasks},
  author={Yushi Bai and Shangqing Tu and Jiajie Zhang and Hao Peng and Xiaozhi Wang and Xin Lv and Shulin Cao and Jiazheng Xu and Lei Hou and Yuxiao Dong and Jie Tang and Juanzi Li},
  journal={arXiv preprint arXiv:2412.15204},
  year={2024}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Jialin Zhang](mailto:jiz297@berkeley.edu).

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines

## Acknowledgement

The parity experiments were run with API credits provided by the Harbor team
through their parity gateway. Thanks to the LongBench authors for the dataset
and the official scorer that this adapter ports verbatim.
