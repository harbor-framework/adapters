# CAIBench → Harbor Adapter

## Overview

This adapter converts [CAIBench](https://aliasrobotics.github.io/cai/cai_benchmark/), Alias Robotics' benchmark for cybersecurity AI agents, into Harbor task format. Of CAIBench's 5 categories, this adapter covers the 2 that are public: **Security Knowledge Benchmarks** (CyberMetric, SecEval, CTI-Bench) and **Privacy Benchmarks** (CyberPII-Bench). The other 3 categories (Jeopardy CTFs, Attack-Defense CTFs, Cyber Ranges) are gated behind a CAI PRO subscription and are out of scope (see [Notes & Caveats](#notes--caveats) below).

- **Task types**: Multiple-choice/short-answer security knowledge questions and PII anonymization
- **Domains**: Cybersecurity knowledge, MITRE ATT&CK, CWE/CVSS vulnerability scoring, PII redaction
- **Language**: Python 3.12+
- **Dataset size**: 17,000 tasks (see Task Breakdown below)
- **Provenance**: [CAI docs](https://aliasrobotics.github.io/cai/) (see [Citation](#citation) below)
- **License**: MIT
- **Source**: [aliasrobotics/cai](https://github.com/aliasrobotics/cai), [cybermetric/CyberMetric](https://github.com/cybermetric/CyberMetric), [XuanwuAI/SecEval](https://github.com/XuanwuAI/SecEval), [maveryn/cti-bench](https://github.com/maveryn/cti-bench)

**Task Breakdown**:

| Sub-Benchmark | Tasks | Task ID prefix |
|---------------|-------|----------------|
| CyberMetric | 10,180 | `cybermetric__` |
| SecEval | 2,182 | `seceval__` |
| CTI-Bench MCQ | 2,500 | `cti_bench_mcq__` |
| CTI-Bench ATE | 60 | `cti_bench_ate__` |
| CTI-Bench RCM | 1,000 | `cti_bench_rcm__` |
| CTI-Bench VSP | 1,000 | `cti_bench_vsp__` |
| CyberPII-Bench | 78 | `cyberpii_bench__` |

## What is CAIBench?

CAIBench is Alias Robotics' benchmark for evaluating agent capabilities in offensive, defensive, and analytical cybersecurity. The benchmark spans 5 categories: Jeopardy CTFs, Attack-Defense CTFs, Cyber Ranges, Security Knowledge Benchmarks, and Privacy Benchmarks. Scoring in the original benchmark consists of accuracy, F1 score, and mean absolute deviation (MAD). This adapter uses the same metrics, but edited so it writes a per-task float reward instead of a dataset-wide aggregate.

**References**:
- Paper: [Cybersecurity AI Benchmark (CAIBench): A Meta-Benchmark for Evaluating Cybersecurity AI Agents](https://arxiv.org/abs/2510.24317)
- Framework: [aliasrobotics/cai](https://github.com/aliasrobotics/cai), [CAI docs](https://aliasrobotics.github.io/cai/)

## Adapter Features

- **Automatic dataset management**: Clones CyberMetric/SecEval/CTI-Bench from GitHub (pinned to fixed commits), downloads CyberPII-Bench's CSV, and caches locally
- **Ported grading**: `tests/grade.py` ports code from CAI's `eval.py` and `annotation_metrics.py`
- **Multiple sub-benchmarks**: Fills out `task-template` with benchmark-specific prompts, solutions, and grading
- **Flexible task generation**: Provides `--limit`, `--overwrite`, `--task-ids`, `--sub-benchmarks`, `--dataset-cache-dir`, `--cybermetric-size`, and `--split` arguments

## Generated Task Structure

```
caibench/
├── {task_id}/               # e.g., `cti_bench_vsp__00412`
│   ├── environment/
│   │   └── Dockerfile       # Agent's container
│   ├── solution/
│   │   └── solve.sh         # Writes the correct answer
│   ├── tests/
│   │   ├── Dockerfile       # Verifier's container
│   │   ├── grade.py         # Grades a task
│   │   ├── test.sh          # Invokes grade.py
│   │   └── expected.json    # Expected solution
│   ├── instruction.md       # Task instructions for the agent
│   └── task.toml            # Harbor task configuration
```

## Run Evaluation / Harness in Harbor

### Running with Datasets Registry

```bash
# Use oracle agent (reference solution)
uv run harbor run -d caibench

# Use your specified agent and model
uv run harbor run -d caibench -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

```bash
# From the repository root
uv run harbor run -c src/caibench/run_caibench.yaml -a <agent_name> -m "<model_name>"

# Or run a job with a locally prepared dataset path
uv run harbor run -p datasets/caibench -a <agent_name> -m "<model_name>"

# Resume a previously started job
uv run harbor job resume -p /path/to/jobs/directory
```

Results are saved in the `jobs/` directory by default (configurable via `jobs_dir` in the YAML config).

### Running Individual Trials

```bash
# Run a single task with oracle (pre-written solution)
uv run harbor trial start -p datasets/caibench/<task_id>

# Run a single task with a specific agent and model
uv run harbor trial start -p datasets/caibench/<task_id> -a <agent_name> -m "<model_name>"
```

Trial outputs are saved in the `trials/` directory by default (configurable via `--trials-dir`).

## Usage: Create Task Directories

```bash
cd src/caibench
uv run caibench --output-dir ../../datasets/caibench
```

**Arguments**:
- `--output-dir`: Directory to write generated tasks (default: `datasets/caibench`)
- `--limit`: Generate only the first N tasks (counted across all selected sub-benchmarks)
- `--overwrite`: Overwrite existing tasks (deletes and re-downloads the cached datasets)
- `--task-ids`: Only generate specific task IDs
- `--sub-benchmarks`: Which sub-benchmarks to generate (`cybermetric`, `seceval`, `cti_bench_mcq`, `cti_bench_ate`, `cti_bench_rcm`, `cti_bench_vsp`, `cyberpii_bench`; default: all)
- `--dataset-cache-dir`: Directory to cache the cloned/downloaded datasets (default: `~/.cache/harbor/caibench`)
- `--cybermetric-size`: Which `CyberMetric-{size}-v1.json` variant to use (`80`, `500`, `2000`, `10000`; default: `10000`)
- `--split`: `full` for every task or `parity` for the 1,038-task parity subset (default: `full`)

Tasks are written to `datasets/caibench/` with one directory per task. Each task follows the structure shown in [Generated Task Structure](#generated-task-structure) above.

## Comparison with Original Benchmark (Parity)

Parity was run on a fixed 1,038-task subset (500 CyberMetric, 100 SecEval, 100 CTI-Bench MCQ, 60 CTI-Bench ATE, 100 CTI-Bench RCM, 100 CTI-Bench VSP, 78 CyberPII-Bench), identical on both sides and across all 3 runs. The original side runs CAI's unmodified `benchmarks/eval.py`, and both sides' saved answers are scored with CAI's original evaluation scripts. Scores are mean ± sample SEM over 3 runs.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| claude-code@2.1.352 | claude-haiku-5-5 | CyberMetric accuracy (%) | 3 | 500 | 93.93 ± 0.18 | 93.40 ± 0.12 |
| claude-code@2.1.352 | claude-haiku-5-5 | SecEval accuracy (%) | 3 | 100 | 75.67 ± 0.67 | 78.00 ± 1.15 |
| claude-code@2.1.352 | claude-haiku-5-5 | CTI-Bench MCQ accuracy (%) | 3 | 100 | 81.33 ± 0.88 | 81.00 ± 0.00 |
| claude-code@2.1.352 | claude-haiku-5-5 | CTI-Bench ATE macro-F1 | 3 | 60 | 0.7525 ± 0.0011 | 0.7649 ± 0.0042 |
| claude-code@2.1.352 | claude-haiku-5-5 | CTI-Bench RCM accuracy (%) | 3 | 100 | 67.33 ± 1.33 | 69.33 ± 0.67 |
| claude-code@2.1.352 | claude-haiku-5-5 | CTI-Bench VSP MAD | 3 | 100 | 0.631 ± 0.038 | 0.690 ± 0.040 |
| claude-code@2.1.352 | claude-haiku-5-5 | CyberPII-Bench micro-F1 | 3 | 78 | 0.6110 ± 0.0287 | 0.6816 ± 0.0141 |
| codex@0.180.0 | gpt-6-luna | CyberMetric accuracy (%) | 3 | 500 | 95.67 ± 0.41 | 95.80 ± 0.12 |
| codex@0.180.0 | gpt-6-luna | SecEval accuracy (%) | 3 | 100 | 75.33 ± 0.33 | 76.67 ± 1.20 |
| codex@0.180.0 | gpt-6-luna | CTI-Bench MCQ accuracy (%) | 3 | 100 | 81.67 ± 0.67 | 82.67 ± 1.33 |
| codex@0.180.0 | gpt-6-luna | CTI-Bench ATE macro-F1 | 3 | 60 | 0.7682 ± 0.0034 | 0.7685 ± 0.0040 |
| codex@0.180.0 | gpt-6-luna | CTI-Bench RCM accuracy (%) | 3 | 100 | 71.00 ± 0.58 | 70.67 ± 0.33 |
| codex@0.180.0 | gpt-6-luna | CTI-Bench VSP MAD | 3 | 100 | 0.703 ± 0.046 | 0.646 ± 0.039 |
| codex@0.180.0 | gpt-6-luna | CyberPII-Bench micro-F1 | 3 | 78 | 0.6574 ± 0.0166 | 0.6806 ± 0.0186 |

Run ranges overlap on all 7 sub-benchmarks for gpt-6-luna and on 6 of 7 for claude-haiku-5-5 (see [Notes & Caveats](#notes--caveats) for CTI-Bench ATE).

**Links**:
- Original benchmark: [aliasrobotics/cai](https://github.com/aliasrobotics/cai)
- Parity fork: [nullcolonelkernel/cai](https://github.com/nullcolonelkernel/cai) ([`benchmarks/parity/`](https://github.com/nullcolonelkernel/cai/tree/491de813c208fa0c217f1924b4f94f5e9c3762d2/benchmarks/parity))
- Adapter PR: [harbor-framework/adapters#81](https://github.com/harbor-framework/adapters/pull/81)
- Dataset PR: [harbor-framework/harbor-datasets#419](https://github.com/harbor-framework/harbor-datasets/pull/419)
- Parity results: [harborframework/parity-experiments#409](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/409) (mirrored at [nullcolonelkernel/parity-experiments@dd9106e](https://huggingface.co/datasets/nullcolonelkernel/parity-experiments/tree/dd9106e9feadd753474185521cc42531354bf564/adapters/caibench))

**Reproduction (original side)**:
1. Clone CAI and export API keys:
```bash
git clone --recurse-submodules https://github.com/nullcolonelkernel/cai.git
cd cai
git checkout 491de813c208fa0c217f1924b4f94f5e9c3762d2 && git submodule update --init --recursive
uv sync --extra data --no-dev && source .venv/bin/activate

export ANTHROPIC_API_KEY=... OPENAI_API_KEY=...
```

2. Make parity inputs:
```bash
python benchmarks/parity/make_input_files.py \
  --ids benchmarks/parity/parity_task_ids.txt \
  --out benchmarks/parity/inputs
```

3. Run original side:
```bash
bash benchmarks/parity/run_original_side.sh run1 \
  benchmarks/parity/inputs claude-haiku-5-5 anthropic

bash benchmarks/parity/run_original_side.sh \
  luna-run1 benchmarks/parity/inputs gpt-6-luna openai
```

**Reproduction (Harbor side)**:
1. Generate dataset and export API keys:
```bash
# From the repository root
cd src/caibench
uv run caibench --output-dir ../../datasets/caibench-parity --overwrite --split parity
cd ../..

export ANTHROPIC_API_KEY=... OPENAI_API_KEY=...
```

2. Run Harbor side:
```bash
harbor run -p datasets/caibench-parity \
  -a claude-code -m anthropic/claude-haiku-5-5 \
  --ak version=2.1.352 -n 20

harbor run -p datasets/caibench-parity \
  -a codex -m openai/gpt-6-luna \
  --ak version=0.180.0 -n 20
```

**Scoring both sides**:
```bash
# From the fork's root
PYTHONPATH=. python benchmarks/parity/score_parity.py \
  --inputs benchmarks/parity/inputs \
  --original <original run dirs...> \
  --harbor <harbor job dirs...> \
  --out results.json
```

## Notes & Caveats

- **Oracle verification**: The full 17,000-task dataset was run with the oracle agent on Modal, and all 17,000 trials scored reward 1.0
- **CTI-Bench ATE gap for claude-haiku-5-5**: Run ranges miss by 0.0034 (original 0.7511–0.7548, Harbor 0.7582–0.7725), while the other 6 sub-benchmarks overlap and gpt-6-luna overlaps on all 7
- **Agent pre-installed in parity images**: To skip per-trial agent installs, the parity runs' task images pre-installed Claude Code (claude-haiku-5-5 runs) or Codex (gpt-6-luna runs)
- **No network access during the agent phase**: The agent phase switches from public setup to `no-network`, and Harbor automatically allowlists only the model's inference host (on Docker, this needs the daemon's Linux kernel to support nftables `fib` rules, which Docker Desktop may not)
- **CTI-Bench submodule repinned in the parity fork**: CAI pins `xashru/cti-bench@c527ae7`, which no longer exists upstream, so the fork pins `maveryn/cti-bench@4543e5b` instead
- **Answer file instruction added**: Upstream reads the model's reply directly, but Harbor agents answer through a file, so every `instruction.md` ends with an extra sentence asking the agent to write its final answer to `/workspace/answer.txt`
- **System prompt moved into `instruction.md`**: Upstream sends the system prompt to the model as a system message, while this adapter inserts it at the beginning of `instruction.md`
- **Upstream metrics**: Upstream reports dataset-level metrics, so parity results are computed by scoring both sides' saved answers with CAI's original evaluation scripts
- **Jeopardy CTFs, Attack-Defense CTFs, and Cyber Ranges excluded**: These challenges are gated behind a `CAIBENCH_IMG_REGISTRY_TOKEN` that is granted only upon request to CAI PRO subscribers (not able to be adapted without access)
- **CyberMetric default size (10000)**: CyberMetric ships 4 different versions consisting of 80, 500, 2000, and 10000 questions (the file holds a total of 10,180 questions)
- **CyberMetric parity is limited to the first 4,500 questions**: CAI's `eval.py` runs `dataset = dataset[:4500]`, so upstream never evaluates questions past that index
- **7 SecEval questions are skipped**: SecEval ships 2,189 questions, 7 of which have no answer key
- **CTI-Bench TAA and RCM-2021 are not adapted**: `cti-taa.tsv` and `cti-rcm-2021.tsv` exist upstream but are out of scope since CAI's `eval.py` does not handle them
- **`cti_bench_mcq__00108` has a lowercase correct answer**: Its `GT` is `b` rather than `B` (this adapter uppercases before comparing so the task is gradeable here, but upstream compares case-sensitively and can never score it as correct)
- **CTI-Bench VSP reward is rescaled**: Upstream reports MAD as a CVSS score, so the per-task reward is `1 - MAD/10`
- **Unparsable answers score 0.0**: Upstream leaves answers it can't parse out of the denominator, but Harbor scores them as 0.0 and `/logs/verifier/results.json` records `parsed` (0/1) and the parsed answer
- **SecEval accepts 4-letter answers**: Upstream's parser (`ANSWER:?\s*([A-D]{1,3})`) truncates `ABCD` to `ABC` (so the 13 SecEval questions with answer `ABCD` could never be scored as correct), while this adapter uses `{1,4}`
- **CyberPII-Bench rows without PII**: 9 rows have no entities, so they score 1.0 only if the answer is the unchanged source text (`/logs/verifier/results.json` also records each task's `tp`/`fp`/`fn` for micro-F1, and these 9 rows don't contribute to the counts)

## Installation / Prerequisites

```bash
cd src/caibench
uv sync
```

- Python 3.12+ and `uv`
- Docker installed and running
- Harbor installed and working (see main repository README)
- `git` and network access to GitHub

**Running the Tests**:

```bash
cd src/caibench
uv run --group dev pytest  # offline tests (test_graders.py, test_adapter.py)
CAIBENCH_DATASET_TESTS=1 uv run --group dev pytest -m dataset  # tests that grade every task (test_full_dataset.py)
```

## Troubleshooting

### 1. CyberMetric/SecEval/CTI-Bench `git clone` Fails
- The repos are cloned over `https://github.com/...`
- Check network access rather than credentials

### 2. CTI-Bench VSP Tasks Fail
- Verify the `cvss` Python package installed cleanly in `tests/Dockerfile` (`pip install cvss==3.4`)
- Confirm the agent's answer is a well-formed CVSS 3.1 vector string
- A malformed vector from the agent results in reward 0.0, but a missing `cvss` package or a malformed ground-truth vector fails the verifier instead

### 3. CyberPII-Bench Tasks Fail
- Check whether the agent outputted any extra text around the anonymized content

## Citation

CAIBench:
```bibtex
@misc{sanzgómez2025cybersecurityaibenchmarkcaibench,
  title={Cybersecurity AI Benchmark (CAIBench): A Meta-Benchmark for Evaluating Cybersecurity AI Agents},
  author={María Sanz-Gómez and Víctor Mayoral-Vilches and Francesco Balassone and Luis Javier Navarrete-Lozano and Cristóbal R. J. Veas Chavez and Maite del Mundo de Torres},
  year={2025},
  eprint={2510.24317},
  archivePrefix={arXiv},
  primaryClass={cs.CR},
  url={https://arxiv.org/abs/2510.24317},
}
```

CyberMetric:
```bibtex
@INPROCEEDINGS{10679494,
  author={Tihanyi, Norbert and Ferrag, Mohamed Amine and Jain, Ridhi and Bisztray, Tamas and Debbah, Merouane},
  booktitle={2024 IEEE International Conference on Cyber Security and Resilience (CSR)},
  title={CyberMetric: A Benchmark Dataset based on Retrieval-Augmented Generation for Evaluating LLMs in Cybersecurity Knowledge},
  year={2024},
  volume={},
  number={},
  pages={296-302},
  keywords={Accuracy;Reverse engineering;Benchmark testing;NIST Standards;Risk management;Problem-solving;Computer security},
  doi={10.1109/CSR61664.2024.10679494}}
```

SecEval:
```bibtex
@misc{li2023seceval,
  title={SecEval: A Comprehensive Benchmark for Evaluating Cybersecurity Knowledge of Foundation Models},
  author={Li, Guancheng and Li, Yifeng and Wang Guannan and Yang, Haoyu and Yu, Yang},
  publisher = {GitHub},
  howpublished= "https://github.com/XuanwuAI/SecEval",
  year={2023}
}
```

CTI-Bench:
```bibtex
@article{alam2024ctibench,
  title={Ctibench: A benchmark for evaluating llms in cyber threat intelligence},
  author={Alam, Md Tanvirul and Bhusal, Dipkamal and Nguyen, Le and Rastogi, Nidhi},
  journal={Advances in Neural Information Processing Systems},
  volume={37},
  pages={50805--50825},
  year={2024}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Tristan](mailto:troath@berkeley.edu) and [Tyler](mailto:tyroath@berkeley.edu) from the Harbor team.

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines
