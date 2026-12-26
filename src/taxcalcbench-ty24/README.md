# TaxCalcBench TY2024

## Overview

Rebuild the 51 synthetic federal tax tasks in the [community release on Harbor Hub](https://hub.harborframework.com/orgs/chenyuan99/datasets/taxcalcbench). The adapter pins [Column Tax's source](https://github.com/column-tax/tax-calc-bench/tree/03afd844ed327e257817257190cfef84d5c97de1) and preserves the published task IDs. It requires no tax service or TaxFront installation.

**Evaluation only.** Follow the [upstream notice](https://github.com/column-tax/tax-calc-bench/blob/03afd844ed327e257817257190cfef84d5c97de1/CANARY.txt). Exclude inputs, answers, responses and reports from training, reinforcement learning, distillation and synthetic training data. Keep the notice and both canaries with any copies.

## What is TaxCalcBench?

[TaxCalcBench](https://github.com/column-tax/tax-calc-bench) measures whether a model can compute a U.S. income tax return from synthetic taxpayer records. The original TY2024 benchmark scores 19 Form 1040 amounts per case. A strictly correct return matches all 19.

## Adapter Features

- Exports the pinned TY2024 inputs, prompt, line map and notices with Git. It reads Python literals without importing upstream code during generation.
- Uses the original prompt with file-based input and output. Agents read `/app/input.json` and write pipe-delimited lines to `/app/return.txt`.
- Extracts only the scored amounts from reference XML. A separate offline verifier reads the answer artifact and writes the strict whole-return reward. Logs also report exact line accuracy and both measures with an inclusive $5 tolerance.
- Copies the upstream MIT license and both canaries into each environment, solution and verifier. The oracle replays the reference amounts to test the harness.

## Generated Task Structure

```text
taxcalcbench-ty24-001/
├── README.md
├── instruction.md
├── task.toml
├── environment/    Dockerfile, input.json, LICENSE, CANARY.txt
├── solution/       solve.sh, LICENSE, CANARY.txt
└── tests/          Dockerfile, test.sh, score.py, expected.json, LICENSE, CANARY.txt
```

## Run Evaluation / Harness

Run the published community version with Docker and Harbor.

```sh
harbor run -d chenyuan99/taxcalcbench@1.0.0 -a oracle
```

For local tasks, generate them first, then run any of these commands from the adapters repository root.

```sh
harbor run -c src/taxcalcbench-ty24/run_taxcalcbench-ty24.yaml
harbor run -p datasets/taxcalcbench-ty24 -a nop
harbor trial start -p datasets/taxcalcbench-ty24/taxcalcbench-ty24-001 -a oracle
```

For a model evaluation, replace `oracle` with the selected agent and supply its model and credentials through Harbor.

## Usage: Create Task Directories

From the repository root, run the following to generate all 51 tasks under `datasets/taxcalcbench-ty24`.

```sh
uv run --project src/taxcalcbench-ty24 taxcalcbench-ty24
```

The adapter numbers cases in lexical order of their upstream directories before filtering. The following example generates only case 017. Remove `--limit 1` to generate both.

```sh
uv run --project src/taxcalcbench-ty24 taxcalcbench-ty24 \
  --output-dir /tmp/ty24 --task-ids taxcalcbench-ty24-017 taxcalcbench-ty24-051 --limit 1
```

Existing tasks are skipped by default. Use `--overwrite` to replace selected task directories. Pass `--source-dir /path/to/tax-calc-bench` to reuse a local Git repository containing the pinned commit. The generator ignores working tree edits.

## Comparison with Original Benchmark (Parity)

Matched model runs are pending coordination with Harbor maintainers. The $0.00 recorded in the metadata is model spend to date. The local oracle and empty-agent checks exercise the harness only.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| Pending | Pending | Strict return accuracy | 0 | 51 | Pending | Pending |

To compare the verifier with Column Tax's evaluator, use a clean checkout of the pinned revision. The integration test covers all 51 cases and compares four metrics for each reference, two boundary perturbations, currency formatting, malformed output and empty output.

```sh
export TAXCALCBENCH_SOURCE="$(mktemp -d)"
git -C "$TAXCALCBENCH_SOURCE" init -q
git -C "$TAXCALCBENCH_SOURCE" fetch --depth=1 --filter=blob:none \
  https://github.com/column-tax/tax-calc-bench 03afd844ed327e257817257190cfef84d5c97de1
git -C "$TAXCALCBENCH_SOURCE" sparse-checkout set --no-cone \
  '/tax_calc_bench/*.py' '/tax_calc_bench/ty24/test_data/' '/LICENSE' '/CANARY.txt'
git -C "$TAXCALCBENCH_SOURCE" checkout --detach FETCH_HEAD
uv run --project src/taxcalcbench-ty24 --with lxml --with numpy \
  python -m unittest discover -s src/taxcalcbench-ty24/tests -v
```

## Notes & Caveats

- This scope excludes TY2025, PDFs and historical model responses. See also the [multi-year Harbor Index contribution](https://github.com/harbor-index/adapters/pull/27).
- The task configuration adds author credits and categorization. The verifier also checks that the scorer wrote a nonempty reward file. These changes affect the package digests. The prompts, inputs, scoring code and reference answers match the community release.
- Answers must be UTF-8 and at most 1 MiB. Missing or malformed line amounts count as zero, following the TY2024 evaluator. Missing, unreadable or oversized answers earn zero on every case.
- The agent environment permits network access as in the published version. The instructions require using only the local case data. The verifier has no network access.

## Installation / Prerequisites

Install Git, uv, Python 3.12 or later, Docker and Harbor (tested with 0.31.0). The generator uses the standard library. The integration test also uses NumPy and lxml for the original evaluator.

## Troubleshooting

If Git cannot fetch the pinned revision, supply a checkout with `--source-dir` and check that its Git object store contains the revision and required blobs. If a verifier returns zero, inspect the verifier logs and check the exact line labels, final pipe-separated amounts and artifact path.

## Citation

Michael R. Bock, Kara Molisee, Zachary Ozer and Sumit Shah (2025). [TaxCalcBench: Evaluating Frontier Models on the Tax Calculation Task](https://arxiv.org/abs/2507.16126).

```bibtex
@misc{bock2025taxcalcbench,
  title = {TaxCalcBench: Evaluating Frontier Models on the Tax Calculation Task},
  author = {Bock, Michael R. and Molisee, Kara and Ozer, Zachary and Shah, Sumit},
  year = {2025},
  eprint = {2507.16126},
  archivePrefix = {arXiv},
  primaryClass = {cs.AI}
}
```

## Authors & Contributions

Column Tax developed the benchmark and original evaluator. The verifier adapts their TY2024 parser under the [MIT license](LICENSE). [Yuan Chen](https://github.com/chenyuan99) built the Harbor community release and this adapter.
