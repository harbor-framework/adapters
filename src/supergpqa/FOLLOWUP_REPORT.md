# SuperGPQA follow-up hardening — 2026-12-25

## Scope

This validation covers adapter code `635728b30be8969215523a421d6f3d5a7ff9fb04` on Harbor **0.31.0**, runtime source `15914b6bf3ada75f581c65bcf7c0715e786c13d7`, Python 3.13.18 and Docker. It is a separate update to the [earlier validation](REVIEW_FIXES_REPORT.md). No new model calls or full-bank Oracle rerun are claimed.

## Grader and admission policy

The grader clears both `result.json` and `reward.txt` before processing. Each new output is written to a same-directory temporary file, flushed, and published with `os.replace`; reward is published last as the completion marker. Two individually atomic replacements do not form a two-file transaction. If reward publication fails, a diagnostic result can exist without a completed reward. Gold-record, scorer and genuine I/O failures remain visible exceptions.

The answer is opened once with `O_NOFOLLOW | O_NONBLOCK`, then checked with `fstat`. Only regular UTF-8 files are admitted. Missing, non-regular, symbolic-link, undecodable, unreadable and oversized submissions receive zero. The bounded read checks both the descriptor's size and at most `max_bytes + 1` bytes, including growth after the initial size check. It never truncates a response and scores the prefix.

The **1 MiB (1,048,576 byte)** default is configurable through the trusted grader's `--max-answer-bytes` option. This is an **adapter-specific admission policy, not an upstream SuperGPQA scoring rule**. The maximum among the 300 preserved Harbor replies is **1,222 bytes**, leaving over 850 times the observed maximum. This is empirical headroom, not a universal token-to-byte bound. Future matched experiments must account for admission-policy differences on both sides. The limit acts after artifact transfer and does not bound Harbor upload/collection resource use.

The unit path-replacement control verifies that changing the pathname after opening does not retarget the open descriptor. This does not claim protection against arbitrary writers to the same inode; the separate-verifier artifact boundary remains part of the threat model.

## Network policy

Generated tasks use `agent.network_mode = "allowlist"` with **no default hosts**. Provider domains belong in run configuration, using repeatable `--allow-agent-host` flags or `agents[].extra_allowed_hosts`. The direct parity agent calls inference from the host and needs no sandbox provider access. No standard CLI-agent experiment is claimed.

The separate verifier execution explicitly uses `network_mode = "no-network"`. Trusted setup and Docker builds keep their installation access; this does not claim the whole build/setup pipeline is offline.

## Executed controls

All native controls use `m-a-p/supergpqa-060d1632f1644d4990af62065b597fdd` and separate verification.

| Native control | Reward | Observed behavior |
|---|---:|---|
| Oracle reference `Answer: D` | 1 | Correct reference |
| Valid wrong option `Answer: A` | 0 | Incorrect answer |
| Empty default agent allowlist, then correct answer | 1 | Public JSONL and provider both blocked during solving |
| Runtime provider allowlist override, then correct answer | 1 | JSONL blocked, provider returns unauthenticated HTTP 401 |
| Invalid UTF-8 | 0 | `invalid_answer_encoding` |
| Over 1 MiB | 0 | `answer_too_large` |
| Directory answer | 0 | `invalid_answer_type` |
| FIFO | 0 | Artifact collection refuses input; grader sees `missing_answer` |
| Symlink to regular file | 0 | Artifact collection refuses input; grader sees `missing_answer` |
| Broken symlink | 0 | Artifact collection refuses input; grader sees `missing_answer` |
| Mode-000 answer | 0 | Artifact collection cannot read input; grader sees `missing_answer` |
| Missing answer | 0 | `missing_answer` |
| Verifier network diagnostic variant plus Oracle | 1 | Both external URLs blocked from verifier; normal grading succeeds |

The final row adds only a trusted network probe to a copied verifier entrypoint and is explicitly labeled a diagnostic variant. Source templates contain no network probe. Setup of the agent network controls can read 32 bytes from the same pinned JSONL (HTTP 200), distinguishing phase restrictions from a disconnected sandbox.

These controls have no final trial-level verifier exceptions. Intentional malformed-input **artifact collection failures are retained**, not presented as clean artifact uploads. In particular, mode 000 scores zero because collection fails before the root verifier can read it, rather than proving root cannot read mode-000 files. The first diagnostic assertion incorrectly expected that case to score one; its original log and trial are retained, and the expectation was corrected after tracing the collection failure.

A separate **direct Docker grader control**, not a Harbor trial, runs as UID/GID 65534 with capabilities dropped, no network and a mode-000 answer. It receives `unreadable_answer`, reward 0. This separately exercises actual unreadability at the grader boundary.

**46 behavioral/differential tests** pass. They include exact size limits, bounded growth, nonblocking FIFO handling, link rejection, path replacement, permission rejection, real-I/O error propagation via fault injection, stale-output cleanup, scorer/gold errors and interrupted atomic publication. Ruff lint/format and ty pass. Structural validation: 30 passes, zero errors, two existing warnings (unknown billed USD and the indirect reward-write scan).

## Saved answers and dataset synchronization

All **300 preserved Harbor responses** were regraded through native Harbor 0.31.0 trials with the new grader and offline verifier. **300/300 rewards match**, with no final trial exceptions; the three accuracies remain **46%, 44%, 44%**. There were no new model calls. Original input trials are SHA-256 checked before and after; reconstructed artifacts remain clearly labeled derived sources.

All 26,629 generated task directories are checked: 26,529 full and the same 100 parity UUIDs. Within tasks, only `task.toml` and `tests/grade.py` differ from the preceding payload. Prompts, gold records, reference solutions, parser and scoring files remain byte-identical. All content digests are recomputed, with parity/full digests matching.

Both full and parity payloads passed a representative actual `harbor run -p` Oracle smoke (reward 1, separate verification, zero trial exceptions). All **53,270 exported/staged blobs** were checked, **53,262 files** changed and no unrelated paths were staged. Dataset revision: `8582d72f12d33932c8a9cdf2dfb8e14a6803e18b`. The evidence includes per-path blob maps and both dataset manifests, not only a count summary.

The historical full-bank Oracle remains the Harbor 0.25.0 shared-verifier run. The earlier 0.27.0 and first 0.31.0 migration/regrade evidence remain separately pinned. This update does not establish full-bank model accuracy, broad sandbox security or parity for every possible submission type.

## Reproduce and evidence

Use Harbor 0.31.0, this adapter's dependencies and the pinned source data. From the adapters repository root:

```bash
PYTHONPATH=src/supergpqa/src python -m pytest src/supergpqa/tests -q
PYTHONPATH=src/supergpqa/src python src/supergpqa/scripts/verify_separate.py \
  --experiment-dir /path/to/preserved-original-experiment \
  --output-dir /path/to/fresh-followup-validation --concurrency 4
PYTHONPATH=src/supergpqa/src:src/supergpqa/scripts \
  python src/supergpqa/scripts/verify_review_fixes.py \
  --task /path/to/fresh-followup-validation/tasks/supergpqa-060d1632f1644d4990af62065b597fdd \
  --output-dir /path/to/fresh-edge-controls
python src/supergpqa/scripts/verify_nonroot_submission.py \
  --task /path/to/fresh-followup-validation/tasks/supergpqa-060d1632f1644d4990af62065b597fdd \
  --output-dir /path/to/fresh-nonroot-control
```

[Pinned HF follow-up evidence](https://huggingface.co/datasets/jialen2/supergpqa-parity-experiments/tree/aa33f9c6fe9489f92847d99fb6f5aaeffaf76f02/adapters/supergpqa/followup_20261225). All 13 new evidence/manifest remote hashes were verified. The archive includes source snapshots, native trials and logs, the separately labeled direct Docker control, runtime freeze, diagnostic history, both dataset manifests and per-path blob maps. Earlier evidence pins remain unchanged.

Maintainer assessment is still needed for the new admission policy and the disclosed model alias, scheduling, original-side harness and standard-agent coverage limitations. Registry publication and post-publication loading tests remain pending the Harbor team. Fresh automated review and formal review-request outcomes are reported separately from locally executed checks.
