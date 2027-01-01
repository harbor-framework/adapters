# Proposed BALROG parity protocol

Status: pending confirmation. No formal model scores. The [machine-readable plan](plan.proposed.json) and [exact IDs](../src/balrog/fixtures/parity_ids.json) define revision `sorted-boxoban-v2`.

## Selection and cost

Use 25/255 cases (9.80%) per side, repeated in three independent paired rounds. The [earlier ten diagnostic pairs](sanity-dec11.md) informed cost and coverage. Eight pairs had 8,192 output tokens with gateway defaults and two used the proposed decoding settings. Start fresh and exclude all ten from formal statistics.

| Game | Selection | Episodes across both sides and all rounds | Estimated USD |
|---|---|---:|---:|
| BabyAI | Four mission types | 24 | 0.15 |
| Baba | Six rule and navigation problems | 36 | 1.48 |
| TextWorld | Three families | 18 | 0.41 |
| Crafter | Seeds 0–2 | 18 | 1.92 |
| NLE | Seed 0 | 6 | 23.97 |
| MiniHack | All eight families at seed 0 | 48 | 0.35 |
| Total | 25 IDs | 150 | 28.28 |

One NLE world limits diversity but saves approximately $48 from the old three-seed design. One MiniHack binary flip changes the suite mean by 2.08 percentage points. The first pair of runs is estimated at $9.43. At 10,000 average NLE calls the total rises to roughly $63. Platform fees, replacement attempts, preflight and standard agents are extra. Confirm a spending ceiling before launch.

## Matched execution

Propose Docker and Harbor 0.27.0 for all rounds on both sides. If Daytona is required, repeat preflight there and freeze one platform before starting. Preserve native budgets, calendar, source and dependency locks. Sort Boxoban filenames on both sides. Use the original BALROG naive text agent at `b7afe79` through the upstream evaluator and the `balrog-native` bridge. Use 2077ai `deepseek-v4.1-flash`, temperature 1, 256 output tokens, thinking disabled, reasoning effort none, text history 16 and no images. Keep concurrency 1 and job retries 0.

Use `scripts/prepare_parity.py --split parity` and preview `scripts/run_attempts.py` as in the README. After agreement, use `--live` per environment, side and round. Store the 2077ai credential outside the repository. Each episode starts in a fresh environment. Preserve submissions, trajectories, provider metadata, costs, task digests and verifier evidence with secrets redacted.

The runner keeps an append-only directory per attempt. On infrastructure interruption, inspect the logs and request a single fresh replacement using the same command plus `--replace TASK_ID --reason provider|host|deadline|collection`. Only replace that side and task. Keep failed attempts and their costs. Stop after a repeated failure. Never replace valid zero scores, deaths or native truncations. A changed configuration requires a separate revision. Do not pool revisions.

## Decision rule

After round 1, validate all 50 episodes with `scripts/analyze_parity.py --first-round`, one manifest and one `--pair NATIVE_ROOT HARBOR_ROOT` per game. Check task coverage, model identity, scores, prompts, timeouts, replay, token usage and actual metered spend before rounds 2–3. The first round counts only if the frozen protocol remains unchanged.

Run the same analyzer with three ordered pairs per game, then `scripts/analyze_suite_parity.py` with six `--analysis` inputs. Compute the mean within each environment and average the six means per round. Report three raw values per side, mean ± sample SEM, and paired MSE. The proposed primary match criterion is overlap of overall run-score ranges. Per-environment ranges are diagnostic. Investigate systematic divergence even with overall overlap. Never adjust the rule after seeing formal results.

## Standard agent

Request a separate Harbor-only row for a pinned Codex version on 16 short IDs (4 BabyAI, 6 Baba, 3 TextWorld, Boxoban Medium, MazeWalk 9x9 and Quest Easy). Confirm agent, model compatibility, number of runs and Docker network support. Keep this experiment outside the paired statistics.
