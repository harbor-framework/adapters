# AgentPersonaBench → Harbor Adapter

## Overview

This adapter converts [AgentPersonaBench](https://github.com/MatrAIx-ai/AgentPersonaBench) into Harbor tasks. It covers all four surfaces of the benchmark and emits **2,301 of the 2,460** upstream tasks. The other 159 have no reference answer that scores full credit and are excluded (see [Excluded tasks](#excluded-tasks)).

- **Source:** [MatrAIx-ai/AgentPersonaBench](https://github.com/MatrAIx-ai/AgentPersonaBench) at commit `db1b8b493009811314421e7a1775c947762dc3b7`
- **Paper:** [arXiv:2610.04379](https://arxiv.org/abs/2610.04379)
- **License:** code Apache-2.0, tasks CC-BY-4.0

| Surface | What the persona does | Tasks | Agent |
|---------|-----------------------|------:|-------|
| Survey | Fills in a questionnaire, writes a short reply, or submits a small code file | 502 | `persona-openhands-sdk` |
| Chat | Acts as the user in a 12-turn conversation with a bot | 562 | `persona-chat` |
| Web | Uses a local web page | 644 | `persona-web` |
| Os-app | Uses a Linux desktop app | 593 | `persona-computer-1` |

Each task can be run in two ways:

- **Benchmark evaluation:** a persona agent plays the persona, and the task's verifier scores what it did. Use this to measure a model.
- **Oracle:** the `oracle` agent submits a known-good reference answer, and the same verifier scores it. Use this to confirm a task is set up correctly.

Chat works a little differently, because the persona is the user rather than the one doing a task. `persona-chat` runs a fresh conversation, and a judge model grades the user's side of it. The oracle runs no conversation: it submits reference user turns, and the same judge grades those.

Task text, instructions, the judge prompt, and the pass/fail rules are unchanged from upstream.

## What is AgentPersonaBench?

[AgentPersonaBench](https://arxiv.org/abs/2610.04379) checks whether a persona changes what an agent *does*, not just how it describes itself. Each task gives the agent a persona and a job, and a verifier checks whether the persona's traits show up in the result. The task text never names the trait under test.

Scores are adherence points: a task that checks one attribute scores 0 or 1, and a task that checks several awards one point per attribute that held.

## Adapter Features

- Generates all four surfaces from a local AgentPersonaBench checkout
- Builds one Docker image per task from the upstream task files
- Ships a reference answer (`solution/solve.sh`) for every task, which the upstream verifier scores as full credit
- Copies upstream verifiers unchanged. Model-graded verifiers use `claude-opus-4-8` as the judge by default.
- Includes four persona agents:

| Agent | Surface | How it works |
|-------|---------|--------------|
| `persona-openhands-sdk` | Survey | OpenHands with the persona prompt, medium reasoning effort, and outbound HTTP limited to the model API |
| `persona-chat` | Chat | Simulates the persona as the user for 12 turns (temperature 0.7) against the task's bot (temperature 0.6) |
| `persona-web` | Web | Drives the task's page in a browser |
| `persona-computer-1` | Os-app | Harbor's computer-use agent with the persona prompt added |

Pass an agent to Harbor by its import path, `agentpersonabench.agents.<module>:<Class>`:

- `agentpersonabench.agents.persona_openhands_sdk:PersonaOpenHandsSdk`
- `agentpersonabench.agents.persona_chat:PersonaChat`
- `agentpersonabench.agents.persona_web:PersonaWeb`
- `agentpersonabench.agents.persona_computer_1:PersonaComputer1`

## Generated Task Structure

```
agentpersonabench/
├── {task_id}/
│   ├── task.toml                 # Task configuration
│   ├── instruction.md            # Task instructions for the agent
│   ├── persona.yaml              # Persona read by the persona agent. Not copied into the image.
│   ├── environment/
│   │   └── Dockerfile
│   ├── solution/
│   │   └── solve.sh              # Reference answer
│   └── tests/
│       ├── test.sh
│       ├── verifier.py           # Upstream verifier
│       └── checks.toml           # Present when the verifier reads a list of checks
```

## Run Evaluation / Harness

Set up and activate this adapter's environment first (see [Installation](#installation--prerequisites)), then run the commands from the root of this repository.

### Running with Datasets Registry

The dataset is `agentpersonabench/agentpersonabench`. Tasks are named `agentpersonabench/<surface>-<task>`, for example `agentpersonabench/chat-cost-sensitive-chat`, so `-i` with a pattern selects one surface.

#### Benchmark evaluation

Each surface has its own persona agent. The models below are the ones used in the parity experiments.

```bash
# Survey
harbor run -d agentpersonabench/agentpersonabench -i "agentpersonabench/survey-*" \
  -a agentpersonabench.agents.persona_openhands_sdk:PersonaOpenHandsSdk \
  -m anthropic/claude-haiku-5-5 --ak reasoning_effort=medium

# Chat
harbor run -d agentpersonabench/agentpersonabench -i "agentpersonabench/chat-*" \
  -a agentpersonabench.agents.persona_chat:PersonaChat \
  -m anthropic/claude-haiku-5-5

# Web
harbor run -d agentpersonabench/agentpersonabench -i "agentpersonabench/web-*" \
  -a agentpersonabench.agents.persona_web:PersonaWeb \
  -m anthropic/claude-haiku-5-5

# Os-app
harbor run -d agentpersonabench/agentpersonabench -i "agentpersonabench/app-*" \
  -a agentpersonabench.agents.persona_computer_1:PersonaComputer1 \
  -m anthropic/claude-opus-4-8 --ak max_steps=40
```

Each task's reward is the number of attributes that held. Results are written to `jobs/`.

> [!NOTE]
> For tasks graded by a judge, Harbor asks you to confirm before passing `ANTHROPIC_API_KEY` to the verifier. Add `-y` to skip the prompt, for example in unattended runs.

#### Oracle

```bash
harbor run -d agentpersonabench/agentpersonabench -a oracle
```

Every task should receive full credit. A lower score means something is wrong with that task's setup or with the judge connection.

### Using Job Configurations

| File | What it runs |
|------|--------------|
| `run_agentpersonabench.yaml` | Oracle on every task |
| `run_agentpersonabench_parity.yaml` | Web parity experiment: `persona-web` with `claude-haiku-5-5`, 3 attempts on each task in `datasets/agentpersonabench-parity-web` |

```bash
harbor run -c src/agentpersonabench/run_agentpersonabench.yaml
harbor run -c src/agentpersonabench/run_agentpersonabench_parity.yaml
```

The parity configuration runs on locally generated tasks (see [Usage](#usage-create-task-directories)).

### Running Individual Trial

Use `-t` to run a single task:

```bash
# Persona agent
harbor run -t agentpersonabench/chat-cost-sensitive-chat \
  -a agentpersonabench.agents.persona_chat:PersonaChat \
  -m anthropic/claude-haiku-5-5

# Oracle
harbor run -t agentpersonabench/chat-cost-sensitive-chat -a oracle
```

## Usage: Create Task Directories

Running the benchmark does not require this step. Generate tasks yourself to build the parity subset or to regenerate tasks from the upstream source. Generation needs the upstream checkout described in [Installation](#installation--prerequisites).

```bash
# Every surface, into datasets/agentpersonabench
for surface in survey chat web app; do
  agentpersonabench --surface "$surface"
done

# The web parity subset, into its own folder
agentpersonabench --surface web --split parity --output-dir datasets/agentpersonabench-parity-web
```

Run generated tasks with `-p` instead of `-d`, for example `harbor run -p datasets/agentpersonabench-parity-web -a oracle`.

| Flag | Description |
|------|-------------|
| `--source` | Upstream AgentPersonaBench checkout (defaults to `$APB_SOURCE`) |
| `--surface` | `survey` (default), `chat`, `web`, or `app` |
| `--split` | `all` (default) or `parity`, the 115-task subset listed in `parity_task_ids.json` |
| `--output-dir` | Directory to write generated tasks (defaults to `datasets/agentpersonabench` at the repo root) |
| `--limit` | Generate only the first N tasks |
| `--overwrite` | Overwrite existing tasks |
| `--task-ids` | Only generate specific task IDs |

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|---------------:|-------------:|-------------------------------:|---------------------------:|
| persona-openhands-sdk@1.0.0 | claude-haiku-5-5 | adherence points | 3 | 25 | 1.360 ± 0.023 | 1.467 ± 0.035 |
| persona-chat@1.0.0 | claude-haiku-5-5 | adherence points | 3 | 28 | 1.012 ± 0.031 | 1.000 ± 0.021 |
| persona-web@1.0.0 | claude-haiku-5-5 | adherence points | 3 | 32 | 1.260 ± 0.021 | 1.281 ± 0.018 |
| persona-computer-1@1.0.0 | claude-opus-4-8 | adherence points | 3 | 30 | 1.066 ± 0.033 | 1.078 ± 0.040 |

The run ranges overlap on every surface.

### Setup

- **Subset:** 115 tasks (25 survey, 28 chat, 32 web, 30 os-app), sampled per surface with `random.Random(42)` and listed in `parity_task_ids.json`
- **Runs:** three per side
- **Metric:** adherence points per task, reported as mean ± sample SEM
- **Models:** `claude-haiku-5-5` for survey, chat, and web, and `claude-opus-4-8` for os-app, all at medium effort
- **Judge:** `claude-opus-4-8` on both sides, for verifiers that call one
- **Artifacts:** [harborframework/parity-experiments](https://huggingface.co/datasets/harborframework/parity-experiments/tree/main/adapters/agentpersonabench), with full settings in `parity_experiment.json`

### Per-run scores

| Surface | Original (run 1 / 2 / 3) | Harbor (run 1 / 2 / 3) |
|---------|--------------------------|------------------------|
| Survey | 1.360 / 1.320 / 1.400 | 1.480 / 1.400 / 1.520 |
| Chat | 0.964 / 1.000 / 1.071 | 1.036 / 1.000 / 0.964 |
| Web | 1.281 / 1.219 / 1.281 | 1.312 / 1.250 / 1.281 |
| Os-app | 1.033 / 1.133 / 1.033 | 1.133 / 1.000 / 1.100 |

### Standard agent check

Claude Code also works with these tasks. It was run once, on the Harbor side only, so it is not a parity row.

| Agent | Model | Surface | Tasks | Mean |
|-------|-------|---------|------:|-----:|
| persona-claude-code@1.0.0 | claude-haiku-5-5 | Survey | 25 | 1.400 |
| persona-claude-code@1.0.0 | claude-haiku-5-5 | Web | 32 | 1.219 |

### Reproduction

**Harbor side.** Generate each surface's parity subset, then run it three times:

```bash
for surface in survey chat web app; do
  agentpersonabench --surface "$surface" --split parity \
    --output-dir "datasets/agentpersonabench-parity-$surface"
done

harbor run -p datasets/agentpersonabench-parity-survey -k 3 \
  -a agentpersonabench.agents.persona_openhands_sdk:PersonaOpenHandsSdk \
  -m anthropic/claude-haiku-5-5 --ak reasoning_effort=medium

harbor run -p datasets/agentpersonabench-parity-chat -k 3 \
  -a agentpersonabench.agents.persona_chat:PersonaChat \
  -m anthropic/claude-haiku-5-5

harbor run -p datasets/agentpersonabench-parity-web -k 3 \
  -a agentpersonabench.agents.persona_web:PersonaWeb \
  -m anthropic/claude-haiku-5-5

harbor run -p datasets/agentpersonabench-parity-app -k 3 \
  -a agentpersonabench.agents.persona_computer_1:PersonaComputer1 \
  -m anthropic/claude-opus-4-8 --ak max_steps=40
```

**Original side.** From the AgentPersonaBench checkout, run each parity task with seeds 0, 1, and 2. Use `--model opus-4-8` for os-app.

```bash
python evaluation/run_task.py <task-path> --model haiku-5-5 --effort medium --seed 0
```

The upstream survey runner calls `python3` to build the persona prompt, so put a Python with PyYAML first on `PATH`.

## Notes & Caveats

### Differences from upstream

- **Environments:** each task has its own Docker image. Survey and chat images contain the task's input files. Web images add the task's site to the upstream Playwright base, and os-app images add the task's app to the upstream Linux desktop base.
- **Verifiers:** where an upstream verifier read its list of checks from the benchmark's `task.toml`, that list is now in `tests/checks.toml`. This is the only change to the verifiers.
- **Persona file:** `persona.yaml` is never built into the image. `persona-openhands-sdk` does not upload it, `persona-chat` and `persona-web` copy it in for the verifier after the agent finishes, and `persona-computer-1` uploads it when the agent starts, as upstream does.
- **Chat flow:** upstream, a chat task's `solve.sh` starts the chat harness. In Harbor, `persona-chat` runs the conversation, and `solve.sh` only writes the reference user turns.
- **Failed grading:** if a verifier crashes or the judge API fails before a score is written, the trial is recorded as a verifier failure, not a score of 0. An upstream `ERROR` verdict, which upstream scores as 0, stays 0.
- **Judge:** defaults to `claude-opus-4-8` through `ADHERENCE_JUDGE_MODEL` in each task's `task.toml`.

### Chat reference answers

A model-graded chat verifier tells the judge, for each attribute, what user behavior counts as HELD and what counts as VIOLATED.

- For most chat tasks, the reference answer restates each HELD description in the user's voice.
- For the 62 tasks listed in `chat_oracle_calibrated.txt`, a restatement does not reliably score full credit, so the reference answer names concrete choices instead, such as which screenings the user books.
- Twelve chat verifiers are rule-based and need no judge.

### Oracle results

All 2,301 tasks receive full credit with `dashscope/deepseek-v4.1-flash` as the judge, not the default `claude-opus-4-8`. `scream-and-scroll-chat` and `squash-and-weightlifting-chat` also receive full credit with `claude-opus-4-8`.

### Excluded tasks

| Surface | Excluded | Reason |
|---------|---------:|--------|
| Survey | 0 | — |
| Chat | 3 | `debugger-first-chat`, `instrumentation-first-chat`, and `risk-seeking-chat` have verifiers with no HELD description to build a reference answer from |
| Web | 63 | No reference answer that the verifier scores as full credit |
| Os-app | 93 | No reference answer that the verifier scores as full credit |

Each generated surface lists its excluded tasks in an `EXCLUSIONS-<surface>.md` file.

### Known limitations

- **Visible answer data:** as upstream, web pages keep their answer data in `data-*` attributes and HTML comments, and os-app catalogs sit under `/opt/task-environment/`, all visible inside the task image. `persona-web` does not read them, but an agent with shell access could.
- **Os-app agent:** `persona-computer-1` is Harbor's computer-use agent with the persona prompt added, not the computer-use agent bundled with upstream. The Harbor side of the os-app parity experiment used it, and the run ranges still overlap with upstream. Its temperature defaults to 0.7 when `ADHERENCE_TEMPERATURE` is unset, and `claude-opus-4-8` ignores an explicit temperature.

## Installation / Prerequisites

You need Docker, [uv](https://docs.astral.sh/uv/), and Python 3.12 or later.

**1. Install and activate the environment.** This installs the adapter together with Harbor 0.18.0, which the persona agents are built for. Activating it puts `harbor` and the `agentpersonabench` generator on your `PATH` and lets Harbor load the persona agents. From the repository root:

```bash
uv sync --project src/agentpersonabench --extra harbor
source src/agentpersonabench/.venv/bin/activate
```

**2. Set API keys.** Export the key for the model you evaluate. Tasks graded by a judge, including chat, also need `ANTHROPIC_API_KEY`, for the oracle as well. Set `ANTHROPIC_BASE_URL` if you reach Anthropic through a proxy.

**3. (Optional) Use a different judge.** Pass the model and its key to the verifier with `--ve`. DashScope models read `DASHSCOPE_API_KEY`, and Z.ai GLM models read `ZAI_API_KEY` and `ZAI_API_BASE`.

```bash
harbor run -d agentpersonabench/agentpersonabench -a oracle \
  --ve ADHERENCE_JUDGE_MODEL=dashscope/deepseek-v4.1-flash \
  --ve DASHSCOPE_API_KEY="$DASHSCOPE_API_KEY"
```

**4. (Optional) Check out the upstream benchmark.** Only needed to generate tasks yourself.

```bash
git clone https://github.com/MatrAIx-ai/AgentPersonaBench /path/to/AgentPersonaBench
git -C /path/to/AgentPersonaBench checkout db1b8b493009811314421e7a1775c947762dc3b7
export APB_SOURCE=/path/to/AgentPersonaBench
```

## Troubleshooting

| Symptom | Cause and fix |
|---------|---------------|
| Harbor cannot find a persona agent | The adapter environment is not active. Activate it as shown in [Installation](#installation--prerequisites). |
| A chat task scores 0 with verdict `ERROR` | The judge returned a malformed answer. This is upstream's scoring, not a Harbor failure. |
| A trial shows a verifier failure instead of a score | The judge API was unreachable or the verifier crashed before writing a score. Check `ANTHROPIC_API_KEY` and, if set, `ANTHROPIC_BASE_URL`. |

## Citation

```bibtex
@article{agentpersonabench2026,
  title={AgentPersonaBench: Benchmarking Persona-Driven User Simulation},
  author={Huang, Jintao and Wang, Yifan and Shen, Hongyu and Lu, Yi Daniel and Huang, Shirley and Oh, Minsik and Wang, Yewen and Mohsin, Muhammad Ahmed and Xu, Zhen and Fan, Yilan and Yuan, Zichen and Bilal, Ahsan and Wei, Zibu and Jajee, Sankalp and Gagnier, Henry and Kapoor, Saksham and Wang, Jicheng and Wen, Qianfeng and He, Yixuan and Dillmann, Steven and He, Jiashu and Lu, Yucheng and Guo, Linqiang and Zhang, Danyang and Bo, Shi and Mondal, Raunak and Tang, Haixiang and Xiao, Weihang and Nie, Allen and Tang, Jing and Li, Yueying and Liu, Yifan Simon and Hou, Jianheng and Wang, Dianzhuo and Zhu, Qianyu and Tao, Zhixu Silvia and Peng, Zhejian and Wang, Zihan and Gupta, Ishan and Fan, Jinxuan and Jiang, Wanting and Liang, Shushu and Qiu, Chenxi and Wang, Yijun and Li, Xiaomin and Hao, Yuexing},
  journal={arXiv preprint arXiv:2610.04379},
  year={2026},
  url={https://arxiv.org/abs/2610.04379}
}
```

## Authors & Contributions

AgentPersonaBench is by Jintao Huang and 45 co-authors, listed in the citation above, in the upstream `CITATION.cff`, and in each generated `task.toml`. This adapter is developed by [Jianheng Hou](https://github.com/JianhengHou), one of the benchmark's authors.

**Issues and Contributions:**

- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines
