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

Not yet run. This will be discussed with the Harbor team.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| \<agent\>@\<agent_version\> | \<model\> | Accuracy / F1 / MAD | \<n\> | \<n\> tasks | \<x% ± y%\> | \<x% ± y%\> |

**Reproduction (original side)**:
CAI's original evaluation scripts, from the root of [aliasrobotics/cai](https://github.com/aliasrobotics/cai) at `6dc7925`:

```bash
# <eval> is either cybermetric, seceval, cti_bench, or cyberpii-bench
python benchmarks/eval.py -d <dataset_file> -B <backend> -m <model_name> -e <eval>
```

**Reproduction (Harbor side)**:
```bash
# From the repository root
cd src/caibench && uv run caibench --output-dir ../../datasets/caibench-parity --overwrite --split parity && cd ../..
uv run harbor run -p datasets/caibench-parity -a <agent_name> -m "<model_name>"
```

## Notes & Caveats

- **Full oracle verification not yet run**: The adapter has been run with the oracle agent on 500 of the 17,000 tasks (reward 1.0), but the full run is still pending
- **No network access on local Docker**: The agent phase switches from public setup to `no-network`, which on Docker needs the daemon's Linux kernel to support nftables `fib` rules (Docker Desktop may not)
- **Answer file instruction added**: Upstream reads the model's reply directly, but Harbor agents answer through a file, so every `instruction.md` ends with an extra sentence asking the agent to write its final answer to `/workspace/answer.txt`
- **System prompt moved into `instruction.md`**: Upstream sends the system prompt to the model as a system message, while this adapter inserts it at the beginning of `instruction.md`
- **Upstream metrics**: Upstream reports dataset-level metrics, so parity results are computed by scoring both sides' saved answers with CAI's original evaluation scripts
- **Parity experiments not yet run**: See [Comparison with Original Benchmark (Parity)](#comparison-with-original-benchmark-parity) above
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
