# SuperGPQA review-fix validation — 2026-12-25

This historical report covers `8937f25`; subsequent changes and validation are
recorded in [FOLLOWUP_REPORT.md](FOLLOWUP_REPORT.md).

## Scope and changes

Validation targets adapter source [`8937f251e16300083ecfcab65a9c88011e244f00`](https://github.com/jialen2/adapters/tree/8937f251e16300083ecfcab65a9c88011e244f00/src/supergpqa), using **Harbor 0.31.0**, the latest stable release checked on 2026-12-25 ([runtime source](https://github.com/harbor-framework/harbor/tree/15914b6bf3ada75f581c65bcf7c0715e786c13d7)). This is offline validation and saved-response regrading, with **zero model calls**. The original parity cohort and historical Oracle evidence are preserved.

- [Answer-boundary fix](https://github.com/jialen2/adapters/blob/8937f251e16300083ecfcab65a9c88011e244f00/src/supergpqa/src/supergpqa/task-template/tests/grade.py#L17-L41): non-file and invalid-UTF-8 answers receive reward 0, as requested by Yiminnn and invi-bhagyesh. Only answer decoding errors are caught; malformed gold records and scorer/infrastructure failures still raise exceptions. Stale rewards are removed first.
- [Agent network policy](https://github.com/jialen2/adapters/blob/8937f251e16300083ecfcab65a9c88011e244f00/src/supergpqa/src/supergpqa/task-template/task.toml#L15-L22): agent-phase egress allows only `app.ppapi.ai`, addressing BardiaKoopah's public-answer lookup concern. Setup retains its default network for trusted installation. Other inference providers need an explicit host override; public networking should not be enabled for closed-book evaluation.
- `parity_pr` now includes the pinned personal HF evidence tree, alongside the shared HF discussion. The README acknowledges API provisioning by the Harbor team / 2077AI. Billed USD remains unknown, rather than being reported as zero.

## Executed controls

All controls use `m-a-p/supergpqa-060d1632f1644d4990af62065b597fdd`, real Docker trials and a separate verifier:

| Submission / execution | Reward | Verifier exception |
|---|---:|---|
| Oracle reference `Answer: D` | 1 | None |
| Valid incorrect option `Answer: A` | 0 | None |
| Correct saved response after network probe | 1 | None |
| Single invalid byte `0xff` | 0 | None |
| Directory at `/app/answer.txt` | 0 | None |
| Missing `/app/answer.txt` | 0 | None |

The network probe uses the exact same pinned public JSONL URL before and during the agent phase. Setup receives HTTP 200 and reads 32 bytes. During solving, the request fails with a DNS-resolution `URLError`. The allowlisted inference domain returns HTTP 401 without credentials, demonstrating connectivity without any authenticated API or model call. This test covers that public source URL and the configured Docker policy; it is not a general sandbox security audit.

Thirty behavioral/differential tests, Ruff lint/format and ty pass. Structural validation reports 30 passes, zero errors and two existing warnings: unknown billed USD and the indirect reward write in `grade.py` called by `test.sh`.

## Saved responses and generated datasets

All **300 saved Harbor submissions** were regraded with the hardened grader using Harbor 0.31.0 native regrade trials: **300/300 rewards match**, zero final exceptions, run accuracies **46%, 44%, 44%**. No agents or model calls were rerun. Original trial files are SHA-256 checked before and after regrading. Derived answer artifacts remain explicitly labeled reconstructed inputs; grader migration hashes are recorded separately.

All 26,629 task directories (26,529 full plus 100 parity) are regenerated from the updated adapter. Prompts, gold records, reference solutions, parser and scoring files remain byte-identical to the previous dataset payload; only `task.toml` and `tests/grade.py` change within tasks. Both `dataset.toml` manifests pin recomputed canonical content hashes. Every parity task has the same digest as its full-bank counterpart. Dataset synchronization is tracked in [harbor-datasets #291](https://github.com/harbor-framework/harbor-datasets/pull/291).

Local dataset-path Oracle smoke on Harbor 0.31.0 passed one representative task from **each** generated payload: reward 1, separate verification, zero exceptions. All 53,270 exported/staged blob hashes were checked; the dataset commit changes 53,262 files and no unrelated paths. Dataset revision: `93097b8a6c8b0097d02da8c4b0217c2ba4d004df`.

The full-bank Oracle has **not** been rerun on this template. The 26,529/26,529 historical result remains the Harbor 0.25.0 shared-verifier run; the 0.27.0 migration report remains a distinct historical validation.

## Reproduce

Install Harbor 0.31.0 and the adapter dependencies, then from the adapters repository root:

```bash
PYTHONPATH=src/supergpqa/src python -m pytest src/supergpqa/tests -q
PYTHONPATH=src/supergpqa/src python src/supergpqa/scripts/verify_separate.py \
  --experiment-dir /path/to/original-experiment \
  --output-dir /path/to/fresh-review-validation --concurrency 4
PYTHONPATH=src/supergpqa/src:src/supergpqa/scripts \
  python src/supergpqa/scripts/verify_review_fixes.py \
  --task /path/to/fresh-review-validation/tasks/supergpqa-060d1632f1644d4990af62065b597fdd \
  --output-dir /path/to/fresh-edge-controls
```

[Pinned HF validation evidence](https://huggingface.co/datasets/jialen2/supergpqa-parity-experiments/tree/18d677a3e6fb4e59b2ca05518d745ccd8c284bd2/adapters/supergpqa/review_fixes_20261225) includes all native trials, reconstructed-answer provenance, network logs, dataset-path smoke jobs, source snapshots, runtime freeze and checksums. All 11 new/updated remote file hashes were verified against the local payload. The original experiment remains pinned at `3b972e12416341af37116fda29edd0bb94181ac3`.

## Remaining review decisions

Maintainers still need to assess the disclosed model-alias fallback, overlapping round scheduling, original-side harness differences and the absence of standard CLI-agent experiments. These fixes do not claim those protocol differences are waived. Registry publication and post-publication loading verification remain pending the Harbor team.
