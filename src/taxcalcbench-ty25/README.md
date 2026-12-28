# TaxCalcBench TY2025

## Overview

Generate the 50 PDF-based cases in [TaxCalcBench v2](https://taxcalcbench.ai/) from [Column Tax revision 03afd84](https://github.com/column-tax/tax-calc-bench/tree/03afd844ed327e257817257190cfef84d5c97de1). Use the default mode for adapter contributions or `--hub-release` to reproduce the task digests of the [community release](https://hub.harborframework.com/orgs/chenyuan99/datasets/taxcalcbench-ty25).

**Evaluation only.** Preserve the [original notice and both canaries](https://github.com/column-tax/tax-calc-bench/blob/03afd844ed327e257817257190cfef84d5c97de1/CANARY.txt). Exclude inputs, answers, model responses and reports from training, reinforcement learning, distillation and synthetic training data.

## What is TaxCalcBench?

Each task asks an agent to compute one return from PDFs and supplemental JSON. The TY2025 release has ten cases per jurisdiction and 264 PDF documents in total.

| Jurisdiction | Return | Scored lines |
|---|---|---:|
| Federal | Form 1040 | 19 |
| California | Form 540 | 14 |
| Illinois | Form IL-1040 | 15 |
| New York | Form IT-201 | 18 |
| Virginia | Form 760 | 16 |

## Adapter Features

- Uses the pinned upstream prompt builder, case-specific instructions and scoring map. IDs preserve the original case names with a `taxcalcbench-` prefix.
- Places the source documents in `/app/input/`. Agents can inspect them locally with Poppler. The prompt includes the supplemental JSON.
- Keeps the oracle and numeric answer key outside the agent image. A separate offline verifier evaluates the UTF-8 artifact at `/app/return.txt` (maximum 1 MiB).
- Awards 1 for a return with every scored line exact and 0 otherwise. Logs also include strict line accuracy and both measures with an inclusive $5 tolerance. Missing, duplicate or malformed amounts count as zero, as in the original TY2025 evaluator.

## Generated Task Structure

```text
taxcalcbench-ty25-ca-001/
├── task.toml
├── README.md
├── instruction.md
├── environment/
│   ├── Dockerfile
│   └── input/     PDFs and remaining_data.json
├── solution/      solve.sh
└── tests/         Dockerfile, score.py, expected.json, test.sh
```

The environment, solution and tests each carry their own copy of the license and evaluation notice.

## Run Evaluation / Harness

Run the published community release with Docker and Harbor.

```sh
harbor run -d chenyuan99/taxcalcbench-ty25@1.0.0 -a oracle
```

For locally generated tasks, run the following from the adapters repository root after generation. Run one job at a time to limit Docker network usage.

```sh
harbor run -c src/taxcalcbench-ty25/run_taxcalcbench-ty25.yaml
harbor run -p datasets/taxcalcbench-ty25 -a nop -n 4
harbor trial start -p datasets/taxcalcbench-ty25/taxcalcbench-ty25-ny-003 -a oracle
```

For a model run, select your agent and model in Harbor. The oracle replays reference amounts and checks only the harness.

## Usage: Create Task Directories

Run from the repository root. Git fetches the pinned commit into a temporary directory. The adapter exports only TY2025 fixtures, notices and five Python modules used by the upstream prompt and evaluator.

```sh
uv run --project src/taxcalcbench-ty25 taxcalcbench-ty25
uv run --project src/taxcalcbench-ty25 taxcalcbench-ty25 \
  --task-ids taxcalcbench-ty25-ny-003 taxcalcbench-ty25-va-001 \
  --limit 1 --output-dir /tmp/ty25-sample
```

Selection precedes the limit. Tasks are sorted by ID. Use `--source-dir /path/to/tax-calc-bench` to reuse a Git repository containing the pinned commit. Existing directories are skipped unless `--overwrite` is supplied. Overwrite replaces selected task directories, including local edits.

To reproduce and check the original Hub package contents in a fresh directory, run the following.

```sh
work=$(mktemp -d)
uv run --project src/taxcalcbench-ty25 taxcalcbench-ty25 --hub-release --output-dir "$work/generated"
harbor download chenyuan99/taxcalcbench-ty25@1.0.0 --output-dir "$work/download"
diff -qr "$work/generated" "$work/download/taxcalcbench-ty25"
```

## Comparison with Original Benchmark (Parity)

Matched agent runs are pending coordination with Harbor maintainers. Model spend to date is $0.00. No agent parity scores have been measured for this adapter.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| Pending | Pending | Strict return accuracy | 0 | 50 | Pending | Pending |

The integration tests compare the four verifier metrics to Column Tax's evaluator for eight submissions per case. They also check prompt fidelity, input bytes, isolation, notices, task selection and overwrite behavior.

```sh
export TAXCALCBENCH_SOURCE="$(mktemp -d)"
git -C "$TAXCALCBENCH_SOURCE" init -q
git -C "$TAXCALCBENCH_SOURCE" fetch --depth=1 --filter=blob:none \
  https://github.com/column-tax/tax-calc-bench 03afd844ed327e257817257190cfef84d5c97de1
uv run --project src/taxcalcbench-ty25 python -m unittest discover -s src/taxcalcbench-ty25/tests -v
```

## Notes & Caveats

- The default configuration adds benchmark author credits and uses the adapter task schema. Only `task.toml` differs from the published 1.0.0 tasks. The optional release mode restores that version's configuration.
- The agent reads files in a container. The original benchmark sends attachments directly to a model. Document tool and network settings when comparing scores. The agent has network access and must keep case files local. Do not file these returns.
- No historical responses, full answer XML or TY2024 case directories are packaged. Some TY2025 cases use prior-year returns as inputs. See the [upstream limitations](https://github.com/column-tax/tax-calc-bench/tree/03afd844ed327e257817257190cfef84d5c97de1#known-issues) and the separate [multi-year contribution](https://github.com/harbor-index/adapters/pull/27).

## Installation / Prerequisites

Install Git, uv, Python 3.12 or later, Docker and Harbor (tested with 0.31.0). uv installs lxml and NumPy for the upstream evaluator. Docker needs access to the Debian package repositories during the first image build.

## Troubleshooting

If the pinned commit cannot be fetched, check that the local source repository contains the required objects. If Docker runs out of address pools, reduce concurrency and run the two jobs sequentially. For a zero reward, check the exact first-column labels, the last pipe-separated amount and the artifact path.

## Citation

[Original TaxCalcBench paper](https://arxiv.org/abs/2507.16126) and [TY2025 data release](https://github.com/column-tax/tax-calc-bench/pull/69).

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

Column Tax created the benchmark and original evaluator. The verifier adapts their TY2025 parsing and metrics under the [MIT license](LICENSE). [Yuan Chen](https://github.com/chenyuan99) built this adapter and the community release.
