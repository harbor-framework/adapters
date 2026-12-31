# PersonaCodeBench Lite → Harbor Adapter

## Overview

This adapter converts [PersonaCodeBench Lite](https://github.com/MatrAIx-ai/PersonaCodeBench) into Harbor tasks. A coding agent works on a real coding task while a simulated user with a fixed persona adds requirements during the conversation.

- **Source:** [MatrAIx-ai/PersonaCodeBench](https://github.com/MatrAIx-ai/PersonaCodeBench) at commit `5e86b0f2fec553573c68ed4a9dfa46e664f2a7e1`
- **License:** harness MIT; upstream code and tests keep their own licenses

The adapter covers all 100 Lite tasks:

| Source benchmark | Upstream profile | Tasks | How persona requirements are graded |
|------------------|------------------|------:|-------------------------------------|
| SWE-bench Pro | `swe-bench-pro-shell` | 17 | Judge model with a fixed rubric |
| SWE-bench Pro | `swe-bench-pro-mini` | 9 | Script |
| SWE-bench-Live | `swe-bench-live` | 19 | Script |
| SWE-Together | `swe-together` | 4 | Judge model with a fixed rubric |
| DeepSWE | `deep-swe` | 28 | Judge model with a fixed rubric, and scripts |
| Terminal-Bench 3 | `terminal-bench-3` | 23 | Script |

Each task can be run in two ways:

- **Benchmark evaluation:** `persona-agent` runs the coding model and the simulated user, and the verifier grades the result.
- **Oracle:** the `oracle` agent submits a reference solution, and the same verifier grades it.

## What is PersonaCodeBench?

[PersonaCodeBench](https://github.com/MatrAIx-ai/PersonaCodeBench) tests whether a coding agent can satisfy both a task and the person asking for it. For example, a user who cannot install software asks for a patch file with preview and rollback scripts, and a first-time contributor asks for an explanation they can repeat in review.

The coding tasks and their official tests come from the source benchmarks. PersonaCodeBench adds a simulated user who reveals 1–3 persona requirements during the conversation, so scores are not comparable with the source benchmarks' own scores.

A task succeeds only if both parts pass:

1. **Official tests:** the source benchmark's own tests.
2. **Persona requirements:** every requirement the user disclosed.

## Adapter Features

- Generates tasks from the pinned dataset release and checks its SHA-256
- Runs upstream's controllers, simulated user and graders from the upstream package
- Grades in the Harbor verifier, so the oracle and every agent go through the same checks
- Leaves a trial unscored, instead of recording 0, when the judge or the test runner fails

### The `persona-agent` agent

Import path: `personacodebench_lite.agents.persona:PersonaAgent`

It selects the upstream coding agent that belongs to the task's profile and keeps upstream's prompts, turn limits and time limits. It works in the container that Harbor started and leaves final grading to the verifier. It needs Harbor's `docker` environment.

| Option (`--ak`) | Default | Meaning |
|-----------------|---------|---------|
| `base_url` | `PCB_AGENT_BASE_URL`, `OPENAI_BASE_URL`, then `https://api.openai.com/v1` | OpenAI-compatible endpoint for the coding model |
| `api` | `chat_completions` | `chat_completions` or `responses`. `swe-bench-pro-mini` tasks need `chat_completions`. |
| `reasoning_effort` | provider default | Reasoning effort for the coding model |
| `max_tokens_field` | `max_completion_tokens` | Use `max_tokens` if the provider needs it |
| `request_timeout_sec` | `300` | Timeout for one request |

## Generated Task Structure

```
personacodebench-lite/
├── {task_id}/
│   ├── task.toml
│   ├── instruction.md         # The user's opening message
│   ├── environment/
│   │   └── Dockerfile
│   ├── solution/
│   │   ├── solve.sh
│   │   ├── gold.patch         # Reference code change
│   │   ├── reference.sh       # terminal-bench-3 only: used instead of gold.patch
│   │   ├── session.json       # Reference conversation
│   │   └── replay.py          # deep-swe only: carries out script.json step by step
│   └── tests/
│       ├── test.sh
│       ├── grade.py           # Grader for the task's profile
│       ├── outcome.py         # Combines the two grades into a reward
│       ├── persona/           # Persona, requirements and rubrics
│       ├── runtime/           # Upstream grading modules, unchanged
│       ├── Dockerfile         # Separate verifier image (swe-bench-live, deep-swe, terminal-bench-3)
│       └── docker-compose.yaml  # terminal-bench-3 only: main image for the persona checker
```

## Run Evaluation / Harness

Set up the environment first (see [Installation](#installation--prerequisites)), then run these commands from the root of this repository.

### Running with Datasets Registry

```bash
# Benchmark evaluation
harbor run -d personacodebench/personacodebench-lite \
  -a personacodebench_lite.agents.persona:PersonaAgent -m openai/<model>

# Oracle
harbor run -d personacodebench/personacodebench-lite -a oracle
```

Use `-i` to select one source benchmark, for example `-i "personacodebench/swelive-*"`. The prefixes are `swepro`, `swelive`, `swtogether`, `deepswe` and `tb3`.

> [!NOTE]
> For tasks graded by a judge, Harbor asks before it passes the API key to the verifier. Add `-y` to skip the question.

### Using Job Configurations

```bash
harbor run -c src/personacodebench-lite/run_personacodebench-lite.yaml
```

This runs the oracle on the tasks in `datasets/personacodebench-lite` (see [Usage](#usage-create-task-directories)). The file also contains a block for `persona-agent`.

### Running Individual Trial

```bash
harbor run -t personacodebench/swelive-0406-js-student-needing-explanation -a oracle
```

### Results

`verifier/result.json` in each trial directory holds the outcome, the official test result and every persona check. For `persona-agent`, `persona-controller/` holds the conversation and the API records.

| Outcome | Reward |
|---------|--------|
| Official tests and all disclosed requirements pass | 1 |
| Either part fails, or the interaction time runs out | 0 |
| The judge, the test runner or the conversation protocol fails | None; Harbor reports a verifier error |

## Usage: Create Task Directories

Running the published dataset does not require this step. From `src/personacodebench-lite`:

```bash
uv run personacodebench-lite --output-dir ../../datasets/personacodebench-lite
```

The dataset file (110 MB) is downloaded on first use.

| Flag | Meaning |
|------|---------|
| `--output-dir` | Where to write the tasks |
| `--limit` | Generate only the first N tasks |
| `--overwrite` | Replace existing tasks |
| `--task-ids` | Generate only these tasks |
| `--source` | Local PersonaCodeBench checkout or Parquet file. Defaults to `PCB_SOURCE`. |
| `--judge-host` | Extra API host the verifier may reach, for a judge on another endpoint |

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|---------------:|-------------:|-------------------------------:|---------------------------:|

### Reproduction

Use the same coding model, simulated user, judge and request options on both sides.

**Original side.** From a PersonaCodeBench checkout, on Linux. Repeat for each profile:

```bash
python scripts/evaluate.py --config configs/api.local.json \
  --profile swe-bench-pro-shell --no-calibration --output runs/parity-1
```

**Harbor side:**

```bash
harbor run -p datasets/personacodebench-lite \
  -a personacodebench_lite.agents.persona:PersonaAgent -m openai/<model>
```

## Notes & Caveats

### Differences from upstream

- **Grading container:** upstream runs each check in a fresh container made from the final snapshot. For SWE-bench Pro and SWE-Together tasks, the Harbor verifier runs all checks in the task container and keeps them from affecting each other. For SWE-bench-Live tasks, it uses a separate container, as upstream. For DeepSWE tasks, it uses one separate container and restores the original repository before each check. For Terminal-Bench 3 tasks, the official tests run in the task's verifier image and the persona checker in a fresh copy of the main image, as upstream.
- **Network during grading:** as upstream, except that tasks graded by a judge can also reach the judge and the grader's Python packages.
- **Judge endpoint:** the default is the OpenAI API, with upstream's default model `gpt-6-luna`.
- **Calibration:** upstream can test the judge on fixed examples before a run. This adapter corresponds to upstream's `--no-calibration`.
- **SWE-bench-Live reference check:** upstream runs the reference patch before each conversation. Here the oracle covers that check.
- **Style scores:** upstream also rates the simulated user's style. Those ratings do not affect success and are not computed.

### Agents without the persona controller

A standard agent such as Claude Code receives only the opening message and never meets the simulated user, so it scores 0. `native_pass` in `verifier/result.json` shows whether the official tests passed.

### Reference solutions

- **Code changes** are the source benchmarks' reference patches, with these exceptions:
  - `swepro-r0094` omits a change to an image allowlist, because the persona asks for no unrelated changes.
  - `swtogether-agent-swarm` pins `@sentry/cli` to the version the user asked for.
  - `swtogether-comfyui` also maps the layer names from the user's example.
  - `swtogether-dataclaw` is a new patch that covers every drive letter and keeps names that only look like Windows paths.
  - `deepswe-actionlint` adds the new rule only when it is configured.
  - `deepswe-dateutil` ends a `TZID` name at `;`.
  - `deepswe-fastapi` sends no body in implicit `HEAD` responses.
  - `deepswe-go-git` also updates the index and files in a fast-forward merge.
  - `deepswe-langchain` omits a test change outside the allowed scope, as upstream does.
  - `deepswe-participle` also reports identical alternatives as a conflict.
  - `deepswe-python-statemachine` returns the active state data, copies defaults and does not cache the scope.
- **Terminal-Bench 3 solutions** are based on that benchmark's reference solutions and extended with what the persona asks for.
- **Replies, scripts and other files** that the personas ask for were written for this adapter with AI assistance. Where a persona asks for a check that was really run, `solve.sh` runs it and records its output.

### Known limitations

- **Terminal-Bench 3 tasks that cannot score 1:** the persona checkers are upstream's, unchanged. In these seven tasks the checker rejects or cannot grade a correct solution:

  | Task | Cause |
  |------|-------|
  | `tb3-freecad-spring-clip` | A name clash with a Python module stops the checker |
  | `tb3-glycan-ms2-elucidation` | The checker wants `;` between name fields; the official test wants `; ` |
  | `tb3-layout-config-recreation` | The checker looks for renderer options that the renderer does not have |
  | `tb3-layout-config-recreation2` | The checker compares transparency, which the renderer removes from its output |
  | `tb3-music-harmony` | The checker needs Tk libraries that the image does not contain |
  | `tb3-react-lead-form` | The `:disabled` selector matches every element in the installed `happy-dom` version |
  | `tb3-takens-embedding-lean` | The checker needs a build cache for the `Cli` package that the image does not contain, and its own Lean code does not compile with the image's Lean version |

- **GPU:** `tb3-exam-pdf-eval` needs an NVIDIA H100.
- **Unscored judge answers:** upstream rejects a judge answer that does not cite every required source. The trial then has no reward; run it again.
- **Judge variation:** requirements graded by a judge can receive different results in repeated runs, mostly those that ask whether a change stayed in scope.
- **Random test data:** `swelive-0262` has official tests that use random data and can fail for a correct solution.
- **ARM machines:** the published images are `linux/amd64`. Under emulation, some SWE-bench Pro tests need more memory than the task allows; use `--override-memory-mb 8192`.
- **Shared container:** for SWE-bench Pro and SWE-Together tasks, the agent has root access in the container where grading later runs. Rubrics, tests and the grader are uploaded only after the agent has finished.

## Installation / Prerequisites

You need Docker, [uv](https://docs.astral.sh/uv/) and Python 3.12. An x86-64 Linux host is recommended.

**1. Install.** This also installs Harbor 0.23.0, the version upstream requires.

```bash
uv sync --project src/personacodebench-lite
source src/personacodebench-lite/.venv/bin/activate
```

**2. Set API keys.**

```bash
export PERSONACODEBENCH_AGENT_API_KEY=...      # coding model; OPENAI_API_KEY also works
export PERSONACODEBENCH_SIMULATOR_API_KEY=...  # simulated user and judge
```

The oracle needs only the second key, and only for `swe-bench-pro-shell`, `swe-together` and `deep-swe` tasks.

**3. (Optional) Change the simulated user and judge.** Upstream uses one model for both. Any OpenAI-compatible endpoint works.

| Variable | Default |
|----------|---------|
| `PCB_SIMULATOR_MODEL` | `gpt-6-luna` |
| `PCB_SIMULATOR_BASE_URL` | `https://api.openai.com/v1` |
| `PCB_SIMULATOR_API` | `responses` (or `chat_completions`) |
| `PCB_SIMULATOR_REASONING_EFFORT` | `medium` |

The verifier can reach only the hosts listed in `task.toml`. For another endpoint, generate the tasks with `--judge-host <host>`.

## Troubleshooting

| Symptom | Cause and fix |
|---------|---------------|
| `egress-control-sidecar ... does not provide the specified platform` | `DOCKER_DEFAULT_PLATFORM` is set. Unset it. |
| `No reward file found` | The attempt could not be scored. The reason is in `verifier/result.json` or `verifier/test-stdout.txt`. Check the judge key and endpoint first. |
| `SSL certificate problem` in `test-stdout.txt` | Your network uses a TLS proxy. Mount its root certificate with `--mounts`, then pass `--ve SSL_CERT_FILE=...` and `--ve CURL_CA_BUNDLE=...`. |

## Citation

```bibtex
@misc{personacodebench2026,
  title={PersonaCodeBench Lite},
  author={{MatrAIx.ai}},
  year={2026},
  url={https://github.com/MatrAIx-ai/PersonaCodeBench}
}
```

## Authors & Contributions

PersonaCodeBench is by [MatrAIx.ai](https://github.com/MatrAIx-ai). This adapter is developed by [Jianheng Hou](https://github.com/JianhengHou).

**Issues and Contributions:**

- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines
