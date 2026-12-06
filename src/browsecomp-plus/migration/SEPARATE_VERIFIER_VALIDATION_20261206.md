# Separate-verifier follow-up — 2026-12-06

Status: **partial — a working judge configuration is still required for the live
wrong-answer check.** The native oracle control passes. A separate wrong-submission
diagnostic scores zero through the inherited missing-key fallback and is explicitly
not accepted as semantic-judge validation.

This addresses [the November 20 maintainer follow-up](https://github.com/harbor-framework/adapters/pull/61#issuecomment-7036507771).
Machine-readable safe evidence: [separate-verifier-20261206.json](separate-verifier-20261206.json).

## Runtime and selected task

- Harbor **0.28.0**, latest stable checked on 2026-12-06, from PyPI; official
  `v0.28.0` resolves to `5e117052dfa4a6262c93fc5d5655473b0ce38969`.
- Python 3.12.12, macOS arm64, Docker Engine 29.0.1 / Docker Desktop 4.53.0.
- Real upstream dataset `Tevatron/browsecomp-plus`, `test`, revision
  `144cff8e35b5eaef7e526346aa60774a9deb941f`; selected query ID **1**, generated
  name **texttron/browsecomp-plus-1**.
- Both native trials use the same generated task, its production agent image,
  the dedicated verifier image, and declared prediction artifact. A trial memory
  override of 2048 MiB bounds these grading-only checks. No BM25 corpus or model
  solver was needed or exercised.

| Control | Native reward | Runtime exceptions | Meaning |
| --- | --- | --- | --- |
| Reference solution / oracle | **1.0** | 0 | Passed the unchanged exact-match scoring branch in a separate verifier |
| Fixed wrong submission, no judge key | **0.0** | 0 | Artifact transfer and fallback diagnostic only; **live semantic negative check pending** |

Both results record `verifier_environment_mode = "separate"` and valid reward
records. Before each submission, the runtime probe found no grader/config,
oracle answer, existing grading log files, or judge credentials in the agent.
The oracle intentionally receives its reference solution later, as part of
Harbor's privileged oracle agent. Trial IDs, file hashes, and probe booleans are
in the safe JSON. Questions, answers, credentials, and full logs are omitted.

## Implementation

- Task-level artifact transfers only `/app/prediction.txt` to the same path in
  the fresh verifier.
- Explicit separate mode and verifier-specific resource/network configuration.
- `tests/Dockerfile` bundles scoring code and generated `config.json`; Harbor
  does not populate dedicated verifier images with tests at runtime.
- A verifier-specific Compose definition uses bridge egress without creating a
  fresh subnet per trial; no agent index/log mounts are inherited.
- Judge configuration uses `BROWSECOMP_JUDGE_API_KEY`,
  `BROWSECOMP_JUDGE_BASE_URL`, and `BROWSECOMP_JUDGE_MODEL`, mapped only into
  verifier variables. Custom agent solver credentials remain separate.
- Removed obsolete host-log mount variables, which expand into invalid mounts
  under Harbor 0.28.0. Harbor now owns those log mounts. Its native lifecycle
  stops the agent and clears verifier logs before grading; the runtime probe
  permits an empty framework-provided log directory.
- Pinned external Harbor to 0.28.0; reference jobs use `n_samples`. Replaced the
  removed Harbor setup-script helper with a local sandboxed Jinja renderer that
  produces the same installer bytes. The installer, original judge prompt,
  scoring Python, reference solution, and historical parity JSON are unchanged.
- Constrained the existing Torch 2.5.1 version in the initial image installation
  instead of downloading a latest Torch/CUDA stack and subsequently downgrading.

## Reproduction

From `src/browsecomp-plus`:

```bash
uv sync --locked --extra agent --group dev
# No model credentials are needed for the reference exact-match control.
uv run --extra agent python scripts/validate_separate_verifier.py --control oracle

# For the complete positive/negative acceptance check:
export BROWSECOMP_JUDGE_API_KEY="..."
export BROWSECOMP_JUDGE_BASE_URL="https://api.openai.com/v1"
export BROWSECOMP_JUDGE_MODEL="gpt-4.1-mini-2025-04-14"
uv run --extra agent python scripts/validate_separate_verifier.py --task-id 1
```

The full harness requires both scores 1/0, valid parsed `correct` booleans, no
trial exceptions, matching submitted artifacts, and a completed live judge
response for the negative. Missing keys, provider errors, malformed judge output,
or fallback zeros cause rejection. `--control wrong` can finish the outstanding
live check without rerunning the oracle. Every invocation needs a fresh output
directory; existing trial material is retained.

The legacy local judge endpoint was unreachable, and no working judge variables
were exported. A usable local configuration has been requested. No solver or
semantic-judge completion call was made for the recorded diagnostics.

## Other validation and retained evidence

- 45 offline tests plus six helper subtests, 12 destination contract tests.
- Clean staged-source structural validation: 31 passes, no errors/warnings.
- Ruff lint/fix, format, configured ty checks and explicit helper type checks pass.
- Clean wheel installation against Harbor 0.28.0 imports/instantiates the custom
  agent and includes the separate-verifier templates.
- Raw generated tasks, submitted artifacts, trial configs/results, verifier and
  agent logs remain under ignored local `datasets/verifier-controls-20261206-*`.
  They are not republished because they contain benchmark plaintext. The safe
  JSON records result/artifact hashes for provenance.
- Historical Hugging Face parity/oracle artifacts and their links remain intact.
  This is not a new model parity experiment or an 830-task oracle rerun.

Failed setup attempts were retained privately and excluded from the scores.
They revealed obsolete Compose mounts and a local network-pool limit; those
paths were repaired. A Docker/BuildKit history-query panic required a normal
Desktop restart; no factory reset, data pruning, or other-project network cleanup
was used.
