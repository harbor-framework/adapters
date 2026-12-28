## HumanEvalPack → Harbor Adapter

## Overview

HumanEvalPack ([OctoPack, arXiv:2308.07124](https://arxiv.org/abs/2308.07124)) extends HumanEval to six languages (Python, JavaScript, Java, Go, C++, Rust) and three task families (Fix, Explain, Synthesize). This adapter converts the **HumanEvalFix** bug-repair family into Harbor tasks.

- **Task type**: repair a single buggy function so that the upstream unit tests pass.
- **Languages**: JavaScript, Java, Go, C++, Rust by default (5 × 164 = 820 problems, **818 tasks** after excluding Go/95 and Rust/32, see *Notes & Caveats*). Python (164 more) can be generated with `--languages python`, but it is already covered by the existing [`humanevalfix`](../humanevalfix) adapter.
- **Source**: Hugging Face [`bigcode/humanevalpack`](https://huggingface.co/datasets/bigcode/humanevalpack), pinned to revision `9a41762f73a8cb23bb5811b73d5aab164efcf378`, split `test`.
- **License**: MIT (same as the upstream dataset).
- **Task naming**: `bigcode/humanevalpack__<lang>-<n>` (directory `<lang>-<n>`), where `<lang>` ∈ {`js`, `java`, `go`, `cpp`, `rust`, `python`} and `<n>` is the upstream problem number (`JavaScript/12` → `js-12`).
- **Main adaptation**: the upstream benchmark prompts an LLM once with the buggy code plus tests and grades the completion. Here an agent gets the same code as a runnable file in a container and edits it in place. A separate verifier runs the upstream tests and checks that execution reached the end of the tests.

## What is HumanEvalPack?

HumanEvalPack was released with OctoPack (Muennighoff et al., 2023) to evaluate instruction-tuned code models across languages. In HumanEvalFix, each of the 164 HumanEval problems has a hand-written bug (6 bug types, e.g. *missing logic*, *value misuse*) in every language. The model sees the buggy function and, in the "tests" variant (`humanevalfixtests-<lang>`), the unit tests, and must produce a fixed function. The original metric is pass@k (pass@1 in the paper), computed by [bigcode-evaluation-harness](https://github.com/bigcode-project/bigcode-evaluation-harness/blob/8fc5bae6479c4fbbb28c3f8b644f6a15b3f3b5bd/bigcode_eval/tasks/humanevalpack.py) with the [`Muennighoff/code_eval_octopack`](https://huggingface.co/spaces/Muennighoff/code_eval_octopack/blob/fee8e8d8ff689a4489e153233778dd36f865e7aa/code_eval_octopack.py) executor. This adapter follows bigcode-evaluation-harness at `8fc5bae` (the base of the parity fork) and the `code_eval_octopack` Space at `fee8e8d`; upstream `process_results` loads the Space without a revision, so these are the revisions in effect for the parity runs.

## Adapter Features

- **Pinned, reproducible generation** from the HF parquet data (`--dataset-revision` to override); stable task names derived from upstream ids.
- **One file per task, runnable as-is**: the agent edits a single file containing the language prefix, `declaration`, the buggy body, and the upstream `test` block (the `humanevalfixtests` context):

  | Lang | File | Run command (shown to the agent) | Pass criterion (see Notes & Caveats) |
  |------|------|----------------------------------|-----------------------------------|
  | js | `/workspace/solution.js` | `node solution.js` | exit code 0 and no program output |
  | java | `/workspace/Main.java` | `javac Main.java && java -cp . Main` | main returns normally, exit code 0 |
  | go | `/workspace/main_test.go` | `go test main_test.go` | exit code 0 and the expected test passes |
  | cpp | `/workspace/solution.cpp` | `g++ -std=c++11 … -lcrypto -lssl && ./a.out` | compiles, reaches the end of main, exit code 0 |
  | rust | `/workspace/src/main.rs` (cargo project) | `cargo test` | `cargo check` succeeds and `cargo test` reports the expected test passing |
  | python | `/workspace/solution.py` | `python3 solution.py` | reaches the end of the tests, exit code 0 |

- The generated file includes the Python/C++ import helpers, the Go imports detected from `test_setup`, and Rust's `fn main(){}` prefix where applicable. Agents can run the file locally with the commands above.
- **Grading**. Harbor collects the edited source as `/logs/artifacts/submission` and starts a fresh container from the task environment. The verifier reads that artifact, so a missing submission cannot fall back to the buggy file baked into the image. It saves the submission as `/logs/verifier/final_<file>`.
- **Test integrity**. The verifier locates the upstream test block in the edited file, allowing whitespace changes from tools such as `gofmt`. It discards everything from that point on and rebuilds the program from the candidate and the trusted tests. The checks for completion and assertion shadowing are described under *Notes & Caveats*.
- **Per-language Docker images** (`src/humanevalpack/dockerfiles/`): Node 20 + `js-md5`; Temurin JDK 17; Go 1.22 with `testify` pre-fetched; Debian g++ with Boost and OpenSSL; Rust 1.83 with the upstream `Cargo.toml` dependencies (`rand 0.4`, `regex 1`, `md5 0.7`) prebuilt. The Go `go.mod`/`go.sum` and Rust `Cargo.toml`/`Cargo.lock` are pinned in `src/humanevalpack/pinned/` (the files used in the parity runs). Offline grading works for every language.
- **Oracle**: `solution/solve.sh` writes the same file with the upstream `canonical_solution`.
- **Data repairs**: five problems whose upstream `declaration` is not a valid prefix of the solutions are repaired at generation time (see *Notes & Caveats*); `tests/config.json` records the repair in `declaration_fix`.
- **Prompt**: follows the OpenHands HumanEvalFix prompt used by the existing `humanevalfix` adapter, generalised to all languages. It keeps the upstream instruction `Fix bugs in <entry_point>.` and adds the file path and test command.

## Generated Task Structure

```
humanevalpack/
├── js-0/
│   ├── task.toml                 # name = "bigcode/humanevalpack__js-0", authors, metadata
│   ├── instruction.md            # fix-the-bug prompt + full buggy file
│   ├── environment/
│   │   ├── Dockerfile            # per-language toolchain
│   │   └── workspace/            # the buggy file (+ Cargo.toml for Rust)
│   ├── solution/
│   │   └── solve.sh              # writes declaration + canonical_solution + tests
│   └── tests/
│       ├── test.sh               # runs verify.py, writes /logs/verifier/reward.txt
│       ├── verify.py             # rebuilds candidate + pristine tests and runs them
│       ├── test_block.txt        # pristine upstream `test` field
│       ├── config.json           # language, file path, source id, dataset revision
│       └── go.mod, go.sum / Cargo.toml, Cargo.lock   # Go / Rust only: pinned build files the verifier uses
├── java-0/
└── ...
```

Adapter code layout:

```
src/humanevalpack/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_humanevalpack.yaml
├── parity/make_sample.py        # draws the 80-task parity sample (seed 20261201)
├── tests/check_verifier.sh      # regression checks for task 0 in each language
└── src/humanevalpack/
    ├── __init__.py
    ├── adapter.py               # HumanEvalPackAdapter: load HF data, write tasks
    ├── languages.py             # per-language program assembly (upstream pre-processing)
    ├── main.py                  # CLI
    ├── parity_sample.json       # included in the installed package
    ├── dockerfiles/             # <lang>.Dockerfile
    ├── pinned/                  # go/{go.mod,go.sum}, rust/{Cargo.toml,Cargo.lock}
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/Dockerfile   # placeholder, replaced per language
        ├── solution/solve.sh
        └── tests/{test.sh,verify.py}
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset is published:

```bash
harbor run -d bigcode/humanevalpack                       # oracle
harbor run -d bigcode/humanevalpack -a <agent> -m "<model>"
```

### Using Job Configurations

```bash
# From the adapters repository root, after generating datasets/humanevalpack
harbor run -c src/humanevalpack/run_humanevalpack.yaml                    # oracle (default)
harbor run -p datasets/humanevalpack -a <agent> -m "<model>"
harbor job resume -p /path/to/jobs/directory
```

### Oracle verification

The [full Harbor oracle job](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/ba01108c642b6ace40cd720d7e6a52360b584f68/adapters/humanevalpack/oracle) passed **818/818** tasks with **0 exceptions** and mean reward **1.000** on December 2–3, 2026. It includes all five repaired tasks (`go-10`, `go-32`, `go-38`, `go-50`, `cpp-38`). The archive contains `harbor_full_818/result.json` and the individual trial directories. This job predates the changes to the build files and verifier isolation.

On December 21, the updated verifier passed **818/818** canonical solutions in Docker batches. A separate Harbor 0.26.0 oracle check passed **11/11** tasks end to end (task 0 for each of the six supported languages and all five repairs). These checks used locally cached language images where registry downloads were unavailable.

As a negative control, the updated verifier also scored the unmodified buggy files. **817/818** received reward 0. Only `cpp-23` passed, consistent with the upstream `strlen` issue described below.

To repeat the full job, generate the tasks in an empty directory and run `harbor run -p datasets/humanevalpack -a oracle` from the repository root.

### Running Individual Trial

```bash
harbor trial start -p datasets/humanevalpack/rust-0                       # oracle
harbor trial start -p datasets/humanevalpack/rust-0 -a <agent> -m "<model>"
```

## Usage: Create Task Directories

```bash
cd src/humanevalpack
uv sync
uv run humanevalpack --output-dir ../../datasets/humanevalpack
```

Flags:
- `--output-dir` — where to write tasks (default `datasets/humanevalpack` at the repo root)
- `--split` — `full` (default) or `parity` (only the 80 tasks in `src/humanevalpack/parity_sample.json`)
- `--limit N` — only the first N problems **of each selected language**
- `--overwrite` — replace existing task directories (otherwise they are skipped)
- `--task-ids` — e.g. `js-0 Java/3 bigcode/humanevalpack__go-7`
- `--languages` — any of `js java go cpp rust python` (default: `js java go cpp rust`)
- `--dataset-revision` — HF revision (default: pinned)
- `--include-excluded` — also generate tasks excluded for upstream defects (currently `go-95`, `rust-32`)

## Comparison with Original Benchmark (Parity)

The upstream harness (bigcode-evaluation-harness) only does single-shot generation, so parity follows **Scenario 2**: the same agent runs on both sides, and the original side is scored with the upstream evaluator (`HumanEvalFixTests.process_results` → `Muennighoff/code_eval_octopack`). Results are pass@1 in %, mean ± sample SEM over 3 runs per side.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| mini-swe-agent@2.4.6 | openai/deepseek-v4.1-flash | pass@1 (%) | 3 | 80 (9.8% of 818) | 99.17 ± 0.42 | 99.58 ± 0.42 |

[Per-run and per-task results](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/ba01108c642b6ace40cd720d7e6a52360b584f68/adapters/humanevalpack/results_collection) cover three runs on each side. The original scores were 98.75 / 98.75 / 100.00. Harbor scored 98.75 / 100.00 / 100.00. Per-task pass rates agree on 79 of 80 tasks (MSE 0.0014); the one difference is java-142 (original 1/3, Harbor 2/3). By language, JS, Go, C++ and Rust are 100% on both sides; Java is 95.83% (original) vs 97.92% (Harbor).

These high scores provide limited evidence about failing solutions or harder tasks. The original runs used a shared container on the Harbor side. On December 21, regrading the 240 archived Harbor submissions with the isolated verifier reproduced all 240 recorded rewards, including the failed `java-142` trial. This replay used the saved source files and made no new model calls.

Setup:
- **Sample**: 16 tasks per language (js, java, go, cpp, rust), drawn with seed `20261201` by `parity/make_sample.py`. The 5 repaired tasks are left out, so both sides see exactly the upstream data. The list is in `src/humanevalpack/parity_sample.json`.
- **Same input on both sides**: the original side builds the runnable file and the instruction with the same rules as the adapter (verified identical for all 80 tasks), in the same per-language images with mini-swe-agent 2.4.6 installed the way Harbor installs it. Agent timeout is 600 s on both sides.
- **Scoring on the original side**: the edited file is cut at the upstream test block (same rule as `tests/verify.py`), and the part before it is passed to the upstream `process_results` as the generation, one problem at a time.
- **Infrastructure failures**: trials that failed before the agent started (agent install network errors, Docker build errors, setup timeouts) were re-run on both sides and are not counted. Agent and model failures, including timeouts, count as unsolved.
- **Versions and settings**: Harbor 0.26.0 on a Windows host (Docker Desktop); mini-swe-agent 2.4.6 on both sides. Runs were made on 2026-12-01 (original runs 1–3, Harbor runs 1–2) and 2026-12-02 (Harbor run 3).
- **Model and endpoint**: `openai/deepseek-v4.1-flash` through the third-party OpenAI-compatible endpoint `https://app.ppapi.ai/v1`. Harbor's guide asks for a dated model ID, but this endpoint only serves the undated alias for this model (its `/v1/models` list has `deepseek-v4.1-flash` and no dated variant), so the run dates above are the best pin available.
- **Differences in the agent config**: the trajectories' `info.config` differs between sides in two ways. `agent.cost_limit` is 3.0 on the original side and 0 (no limit) on Harbor; no trajectory ended on the cost limit. Harbor also sends an `X-Session-ID` header; the original side does not.

Attempt ledger (everything that was run but is not in the reported numbers, or needs a label):
- **Verifier rule change during run 1.** Harbor run 1 and original run 1 were first made with an exact-match rule for the test block. Agents often run `gofmt` over the whole Go file, which re-indents the test block, so that rule failed most Go trials (Harbor: Go 3/16) even when the fix was correct. Neither attempt kept the agent's final file, so they could not be re-scored. The rule was then changed to the whitespace-insensitive match (commit 8308a48, in both `tests/verify.py` and the original-side scorer), and the affected trials were re-run with the new rule: all 80 trials of Harbor run 1, and the 13 Go trials of original run 1 whose test block had been reformatted (go-7, 31, 42, 48, 49, 72, 82, 83, 91, 107, 117, 130, 145). The discarded first attempts are not counted on either side. Runs 2 and 3 used the final rule from the start.
- **java-119, original run 2.** The trajectory ends with `litellm.InternalServerError … Connection error` after one API call, with no model output. The replacement trial on 2026-12-16 used the same setup and passed. Original run 2 went from 97.50 (78/80) to 98.75 (79/80), and the original mean from 98.75 ± 0.72 to 99.17 ± 0.42. The failed first attempt is kept with the original-side artifacts.

Links:
- Original benchmark: [bigcode-evaluation-harness](https://github.com/bigcode-project/bigcode-evaluation-harness)
- [Original-side harness](https://github.com/Mingqwqqaq/bigcode-evaluation-harness/tree/c73cb839a4aa315a5176736bf8b3d0cccb90b880) at `c73cb83`. The only change since the experiment revision `cd0c3ff` is the README update for the `java-119` recovery.
- Raw artifacts include the [original submissions and scores](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/ba01108c642b6ace40cd720d7e6a52360b584f68/adapters/humanevalpack/original_parity) and the [Harbor trajectories and verifier logs](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/ba01108c642b6ace40cd720d7e6a52360b584f68/adapters/humanevalpack/harbor_parity). Both archives retain discarded attempts.
- Adapter PR: [harbor-framework/adapters#142](https://github.com/harbor-framework/adapters/pull/142)
- [Parity submission to harbor-index/parity-experiments-1 (PR #4)](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/4) and [uploaded files](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/ba01108c642b6ace40cd720d7e6a52360b584f68/adapters/humanevalpack). The [previous submission](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/341) hit the Hub file limit. The new submission contains the same 12 files as the [original mirror](https://huggingface.co/datasets/Mingqwq111/humanevalpack-parity-experiments/tree/5218fb12c8bc034d3fb6c39e4ee08f42ef4a6920/adapters/humanevalpack).
- Dataset PR: [harbor-framework/harbor-datasets#339](https://github.com/harbor-framework/harbor-datasets/pull/339)

Reproduction (original side), from the [bigcode-evaluation-harness fork at `c73cb83`](https://github.com/Mingqwqqaq/bigcode-evaluation-harness/tree/c73cb839a4aa315a5176736bf8b3d0cccb90b880):

```bash
docker build -f harbor_parity/Dockerfile.eval -t humanevalpack-original-eval .
export OPENAI_API_KEY=... OPENAI_BASE_URL=...
uv run --python 3.11 --with datasets --with evaluate python harbor_parity/run_agent.py \
    --output-dir harbor_parity/outputs/run1 --model openai/deepseek-v4.1-flash -n 2
docker run --rm -v "$PWD/harbor_parity:/hp" humanevalpack-original-eval \
    python /hp/score.py --output-dir /hp/outputs/run1
```

Reproduction (Harbor side), from the adapters repository root:

```bash
(cd src/humanevalpack && uv run humanevalpack --split parity --output-dir ../../datasets/humanevalpack-parity)
export OPENAI_API_KEY=... OPENAI_BASE_URL=...
harbor run -p datasets/humanevalpack-parity -a mini-swe-agent -m openai/deepseek-v4.1-flash \
    --ak base_url=$OPENAI_BASE_URL --ak version=2.4.6 -n 3
```

## Notes & Caveats

- **Python overlap**: Python is not in the default set, to avoid duplicating `humanevalfix` (`python-<n>`). Whether this adapter should also own Python is still an open question for the team.
- **Deviations from the upstream executor**:
  - Go: upstream adds detected helper packages by their last path component (`"rand"`, `"md5"`); this adapter writes the full import path (`math/rand`, `crypto/md5`).
  - Upstream truncates model generations at language stop words (for Go these include `"\nfunc"` and `"struct"`). Agents edit files instead of producing a completion, so no truncation is applied. Upstream, the canonical solutions of Go/72, Go/90 and Go/158 fail only because of this truncation; here they pass.
  - C++: upstream prepends `using namespace std;` *before* the includes. Here it comes after them, so the file compiles on its own.
  - Timeouts are more generous than upstream (e.g. `javac` 120 s instead of 5 s × 5 retries; Go wall clock 180 s with `-timeout=20s` as upstream). The run-step timeouts match upstream where they apply.
  - JavaScript requires both a clean exit and empty program output. The [upstream evaluator](https://huggingface.co/spaces/Muennighoff/code_eval_octopack/blob/fee8e8d8ff689a4489e153233778dd36f865e7aa/execute.py#L190-L205) checks only stdout and stderr, so a silent nonzero exit differs.
- **Verifier isolation**. The agent and verifier have separate containers. The verifier uses absolute tool paths, a restricted environment and an unprivileged user for compilation and execution. Go and Rust read their pinned build files from `/tests`. Go ignores saved settings with `GOENV=off`. A verifier exception leaves the trial unscored.
- **Test execution**. A missing or modified test block fails, except for whitespace changes. JS, Java, C++ and Python must reach a completion message after the tests. The JS runner protects `console.assert` against reassignment and checks for any extra output. Go and Rust must report a pass for the expected test name. The Rust verifier qualifies the upstream assertion macros with `::std::` to prevent shadowing.
- **Remaining limitations**. The submitted code and tests still run in the same program, as upstream does. A malicious program might interfere with the test runtime or imitate completion output. The checks catch common early exits and assertion overrides and do not guarantee detection of arbitrary tampering.
- **Repaired upstream data** (the canonical solution does not compile upstream for these problems):
  - Go/10, Go/32, Go/38, Go/50: `declaration` omits a helper function that the solution calls (`IsPalindrome`, `Poly`, `EncodeCyclic`, `EncodeShift`). The helper is taken from the upstream `prompt`, without its import block and `//` comments, so no docstring is added (HumanEvalFix gives no docstrings).
  - CPP/38: `declaration` already contains the first lines of the `decode_cyclic` body, which both solutions repeat. It is cut right after the `decode_cyclic` signature.
- **Excluded**: Go/95. The canonical `CheckDictCase` stops after the second key, so the result depends on Go's random map iteration order (oracle passed 14/20 runs locally).
- **Excluded**: Rust/32. The test runs `find_zero` on 100 random polynomials, and the canonical Newton iteration has no iteration limit, so on some draws it never converges and the test hangs until the timeout.
- Generate the excluded tasks anyway with `--include-excluded`.
- **Kept, known weak test**: CPP/23. The tests call `strlen("...")` with string literals, which resolves to the C library `strlen(const char*)` instead of the candidate `strlen(string)`, so the buggy version also passes. It is kept as in upstream.

## Installation / Prerequisites

- Docker running locally
- Harbor CLI with separate verifier and artifact collection support (tested with `uv tool install harbor==0.26.0`). Harbor accepts [`schema_version` and the older `version` spelling](https://github.com/harbor-framework/harbor/blob/99218a4611e3bd76e49ce3b5f977e8c8134ad3ac/src/harbor/models/task/config.py#L801-L849).
- Python ≥ 3.12 and `uv`:
  ```bash
  cd src/humanevalpack
  uv sync
  ```
- First builds download several toolchain images (Node, JDK, Go, GCC, Rust; ~3–4 GB in total). The Rust image also compiles the upstream crate dependencies.
- On Windows, set `PYTHONUTF8=1` when running `harbor adapter init`/`uv run` if you hit `UnicodeDecodeError: 'gbk' codec`.

### Verifier regression tests

From the adapter directory, run this check against task 0 of each generated language. The script tests the buggy file, the oracle, a missing submission, test removal, early exit or assertion replacement, and a deliberate verifier error. The last case should print an error and produce no reward.

```bash
for lang in js java go cpp rust; do
    task="$PWD/../../datasets/humanevalpack/$lang-0"
    docker build -t "hep-check-$lang" "$task/environment" || exit 1
    docker run --rm --network none -v "$task:/task:ro" -v "$PWD/tests:/checks:ro" \
        "hep-check-$lang" bash /checks/check_verifier.sh || exit 1
done
```

## Troubleshooting

- **Rust tasks slow on first run**: the image prebuilds `rand`/`regex`/`md5` into `CARGO_TARGET_DIR=/opt/humanevalpack/rust-target`. Make sure the image build is not timing out (`build_timeout_sec = 1800`).
- **Go `cannot find module`**: grading uses the image's pre-fetched module cache with `GOPROXY=off` and the `go.mod`/`go.sum` in `/tests`. Rebuild the image if the module cache is missing.
- **"test code ... was modified or removed"** in verifier output: the agent edited the trailing test block beyond whitespace. See *Test integrity* above; the agent's final file is in `verifier/final_<file>`.
- **Agent install times out inside task containers** (`AgentSetupTimeoutError`, `curl: (35)`, `Failed to download ...`): installed agents such as `mini-swe-agent` are downloaded at trial start, so they need a working network. If Docker Desktop's embedded DNS is slow on your host, pass a compose overlay that sets public resolvers, e.g. `--extra-docker-compose dns.yaml` with `services: {main: {dns: [1.1.1.1, 8.8.8.8]}}`.

## Citation

```bibtex
@article{muennighoff2023octopack,
  title={OctoPack: Instruction Tuning Code Large Language Models},
  author={Niklas Muennighoff and Qian Liu and Armel Zebaze and Qinkai Zheng and Binyuan Hui and Terry Yue Zhuo and Swayam Singh and Xiangru Tang and Leandro von Werra and Shayne Longpre},
  journal={arXiv preprint arXiv:2308.07124},
  year={2023}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Feikai Gao](mailto:mingqwqqaq@gmail.com).

**Issues and Contributions:**
- Submit issues and pull requests to [harbor-framework/adapters](https://github.com/harbor-framework/adapters)
