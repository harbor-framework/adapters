## Parity plan

The contributor has selected **full-corpus parity: all 62 tasks, three independent runs per side**, using **Codex with an OpenAI model, preferably GPT-6 Astra**. The earlier reviewer discussion proposed DeepSeek Flash v4.1 through the 2077 gateway, 10 tasks and a $50 API allocation because of budget constraints. That allocation is background for the earlier subset proposal, not a technical limit on task coverage. This revision uses the contributor's own Codex access where supported; it does not claim reviewer approval of the revised configuration or completed model runs.

The purpose is to check whether the Harbor adaptation preserves evaluation behavior under matched conditions, not to reproduce published scores from a different model.

### Proposed configuration

- **Benchmark:** all 62 upgrade-v2 tasks at `5dcfc2b81b13dcf58cff49e192e97f1ae05f8dbc`, on both sides (100% of the adapted corpus).
- **Agent:** Codex, with one version and installation method pinned identically on both sides before trials. Upstream previously pinned 0.146.1; the contributor's local CLI reports 0.163.0. Local availability alone does not select the experimental version. Validate Astra compatibility and document any symmetric version update in the original-side fork and Harbor configuration.
- **Model/provider:** prefer `gpt-6-astra` through the contributor's OpenAI access. Another available OpenAI model may be selected during preflight if required for compatibility or resources. Freeze the exact model ID, route and reasoning effort before sanity runs; never silently substitute models or mix models across sides or repetitions. Record a dated/immutable revision if exposed; otherwise disclose the alias and its reproducibility limitation. A model change after sanity starts creates a new experiment revision and requires paired sanity checks again.
- **Authentication/resources:** the local CLI reports ChatGPT login. Verify that the same supported authentication route works in both isolated runners and that usage can be monitored. Desktop/chat availability does not establish container access or sufficient quota. Do not silently switch to separately billed API usage.
- **Repetitions:** 62 tasks × 3 runs × 2 sides = **372 formal task executions**, plus **10 sanity executions** (382 total before preflight probes and infrastructure retries).
- **Metric:** retain upstream binary task pass/fail and report pass@1 as each formal round's fraction of all 62 tasks passed. Report the three round scores per side and their mean ± sample SEM.
- **Concurrency:** start with one active trial total, alternating sides. Freeze any later concurrency choice before formal runs and record it on both sides.

### Full task manifest and sanity subset

Generate with the existing `--split full`. Before trials, save the sorted 62 upstream IDs, corresponding Harbor task names, source revision and generated-input hashes in an experiment manifest. Assert exact ID-set equality across both sides and every round. No separate `--split parity` implementation is needed for full-corpus runs. Do not replace or exclude tasks based on model success or failure.

Use these five fixed tasks for the paired sanity phase only; they do not replace the full formal corpus:

| Task ID | Coverage motivating selection |
|---|---|
| `task-upgrade-v2-a1b2c3` | Deprecated imports/context variables and preservation of task IDs |
| `task-upgrade-v2-23f2a0` | Bundle-safe imports, sibling packages and trigger placement |
| `task-upgrade-v2-2c5f8a` | Provider compatibility |
| `task-upgrade-v2-cosme01` | Cosmos configuration/API and dependency migration |
| `task-upgrade-v2-dgfh01` | DAG Factory YAML, loader, provider and callback migration |

### Preflight and alignment gates

1. Record upstream, adapter and Harbor revisions, agent version, exact model route, package manifests, installation commands and effective launch settings. Verify the Harbor version against current upstream before freezing the experiment.
2. Fix the upstream model resolver's fallback behavior for this experiment: an unrecognized model must not silently become a default model. Preserve the benchmark prompts and scorer; keep any runner/provider changes reproducible in the original-side parity fork.
3. Align prompt text, message-role placement and separators; agent tools, permissions, working directory, reasoning settings, token/turn limits where supported and task timeouts. Use upstream task limits on both sides unless a symmetric change is documented before runs. Publish the effective settings rather than assuming defaults match.
4. Use the full `upstream-runtime` environment, not `scoring-smoke`. Apply the same 331-package runtime lock on both sides and compare installed packages/tools. The existing Docker oracle results do not establish identity with the cached Modal image.
5. Verify access to the original Modal harness and its compute allowance, run upstream `prove` on all 62 tasks, and check both sides' oracles in the final aligned environments. Modal compute is separate from the API quota. If Modal is unavailable, explicitly revise the plan and its scope before substituting a local original-runner experiment; do not label local scorer tests as Modal parity.
6. Start each task, repetition and side in a fresh agent session and workspace. Do not inherit this planning chat, prior solutions, personal instructions, memories, or unrelated plugins/tools. Keep oracle files and verifier-only materials inaccessible to the solving agent; expose only the benchmark-authorized inputs. Record effective instructions and tools on both sides.
7. Store credentials only in runtime secret/environment configuration. Exclude credentials and authorization headers from PR content, tracked files and uploaded artifacts.

### Execution order and budget controls

1. Run the fixed five-task sanity subset **once on each side** (10 additional task executions). Inspect actual model routing, agent trajectories, verifier outcomes, usage, limits and any billed cost. Keep these results separate from the formal three-round arrays.
2. Estimate remaining token usage, wall time and compute from sanity measurements. Check subscription quota/reset behavior or, for an explicitly selected API route, verified pricing and an agreed spending cap. Record output directories, stop conditions and the resource estimate before scaling.
3. Complete formal **round 1 on both sides** using all 62 tasks. Inspect failures and asymmetries before continuing.
4. Complete rounds 2 and 3 symmetrically. Do not finish all three rounds on one side before checking the other.

The earlier $50 gateway allocation does not fund or cap the contributor's separate OpenAI access. Track subscription usage, API charges (if any), and Modal/container compute separately. Subscription access is not unlimited capacity; do not report its token consumption as zero or invent a per-run dollar cost when billing does not expose one. Record the billing basis and unavailable cost measurements explicitly.

For the own-access route, pause on quota exhaustion or rate limits and resume the same frozen experiment when capacity returns; do not change models, omit tasks, or convert missing trials into failures. If the backend/model revision changes while waiting, document the discontinuity and assess whether paired reruns are required. Separately billed API or cloud compute requires an explicit spending limit before launch; this plan is not authorization for unlimited charges. Preserve partial results if resources prove insufficient rather than silently reducing the corpus or repetitions.

Keep genuine agent failures in the scores. Record infrastructure failures separately, preserve all attempts, and explain any retry; never retry to select a better score. Configuration fixes create a new experiment revision, with both sides rerun as needed. Investigate the smallest divergent case before spending on larger reruns.

### Reporting and acceptance

- Preserve per-task/per-round submissions, trajectories, check outcomes, rewards, usage, costs, configuration and infrastructure errors under separate original/Harbor experiment directories.
- Populate `parity_experiment.json` only after real results exist, with `adapted_benchmark_size: 62`, `parity_benchmark_size: 62`, `number_of_runs: 3`, exact agent/model details, and raw three-element run-score arrays.
- Calculate mean and sample SEM from those arrays in consistent units. Apply the repository's run-range criterion: `max(original_runs) >= min(harbor_runs)` and `max(harbor_runs) >= min(original_runs)`. Overlapping SEM intervals alone do not satisfy the criterion. Report that coverage is the complete pinned 62-task corpus, but only three rounds and one agent/model configuration were measured. Inspect per-task disagreements and legitimate solution trajectories even when aggregate ranges overlap; near-ceiling scores can hide harness differences.
- If ranges do not overlap, inspect per-task asymmetries and trajectories and diagnose configuration/environment differences before rerunning. Do not alter checks, select easier tasks or discard genuine failures to obtain a match.
- Update the README parity table, metadata, reproducible commands and actual costs; upload sanitized oracle/parity artifacts and link the result PR. Complete dataset registration as a separate remaining acceptance step.

**Current status:** full-corpus scope is selected by the contributor; model/authentication compatibility, resource accounting and final aligned runner configuration still require preflight. The revised model choice is not represented as reviewer-approved. Existing 62/62 oracle passes and 248/248 scoring comparisons remain implementation evidence, not agent parity results.
