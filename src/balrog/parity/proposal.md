# BALROG Parity proposal

**Pending confirmation.** I propose **22 of 255 fixed instances (8.63%)** covering all six environments. I kept the ten sanity cases and sampled 18 distinct families at seed 0. Crafter and NetHack each have one family, so I added seeds 1 and 2 for both to cover different starting worlds. No model scores were used for selection.

| Environment | Cases | Families (seed 0 unless specified) |
|---|---:|---|
| BabyAI | 4 | GoTo, Pickup, Open, PutNext |
| Baba Is AI | 6 | GoToWin, MakeWin with and without a distractor rule, two-room GoToWin, break-stop GoToWin with distractor objects, MakeYouMakeWin |
| TextWorld | 3 | Treasure Hunter, Cooking, Coin Collector |
| Crafter | 3 | Default (seeds 0, 1, 2) |
| NetHack | 3 | NetHackChallenge (seeds 0, 1, 2) |
| MiniHack | 3 | Medium Boxoban, MazeWalk 9×9, Quest Easy |

**Agent and model.** I propose the pinned BALROG text-only `naive` agent on both sides (via `balrog-native` on Harbor), on Daytona through 2077ai. Use `deepseek-v4.1-flash`, temperature 1, 16 text observations, 256 output tokens per action, thinking disabled and reasoning effort `none`. Both sides use a 60-second SDK timeout, up to three upstream attempts, the original prompts, action limits and native progression scorer. Confirm equal per-environment episode deadlines after Daytona preflight.

**Schedule.** Run the same 22 fixed cases on each side three times, with fresh histories: 44 episodes per paired round and 132 formal episodes total. The ten local sanity pairs are diagnostics outside the formal statistics. A supplementary standard-agent run is awaiting a scope decision.

**API budget.** The two local diagnostic windows increased the 2077ai key's meter by $1.63 and $8.14 ($9.76 total, including unsuccessful attempts). For the 132 formal episodes I estimate **$76.00 additional**, or about **$25.33 for the first 44**. NetHack accounts for about $71.91: seed 0 took 4,092 original and 4,051 Harbor calls. If the 18 formal NetHack episodes average 10,000 calls each at the observed token mix, the formal estimate rises to **$180.72**. Daytona, any extra preflight and a standard-agent evaluation are additional. I propose checking the first paired round against the agreed budget before proceeding. See the [sanity results and budget calculation](sanity-dec11.md).

**Comparison.** Average native progression within each environment, then weight the six means equally. Report raw scores and mean ± sample SEM over three runs per side. Report paired-run MSE (mean of the three squared score differences) and check run-score range overlap overall and by environment. Investigate disjoint ranges or uninformative scores before rerunning. Preserve logs, submissions and grades. Infrastructure failures remain separate from game scores.

Could you confirm the 22-case protocol and budget, how to handle the three oracle limitations, and whether you want a standard CLI-agent evaluation?

## Reproduction

See [exact IDs](../src/balrog/fixtures/parity_ids.json), [plan](plan.proposed.json) and [settings](settings.proposed.json). The original 255-case manifests remain intact. All three repetitions use the same fixed seeds. SEM measures variation across runs on this sample. The ten sanity families are listed in the plan. Formal runs start with fresh histories and new output paths.

From the adapter directory, use the locked Harbor interpreter and pinned sources described in the README.

```bash
python scripts/prepare_parity.py --split sanity --assets-dir /path/to/assets --output-dir prepared-sanity
python scripts/prepare_parity.py --split parity --assets-dir /path/to/assets --output-dir prepared-parity
```

Use the corresponding dataset per environment and pass the same split and `--selection-plan parity/plan.proposed.json` to both launchers. Validate Daytona isolation, collection and correct/wrong controls before inference. Start at concurrency one with no automatic job retries. Record the actual model ID, token use, retries and latency. Agree a common deadline per environment using sanity measurements. The first local pass used 1,800 seconds. The replacement launches allowed 7,200 seconds for Baba TwoRoom and 14,400 for NetHack. Formal deadlines need to account for complete uninterrupted episodes. Stop on missing artifacts, model drift or budget exhaustion. Do not pool different revisions.

## Oracle limitations and proposed treatment

Our preferred comparison preserves the **current published BALROG pin, task selection, budgets and scorer**. We request explicit acceptance of the following reference limitations before paid experiments. If maintainers require corrected benchmark rules, agree a new shared source pin, regenerate both sides and revise this experiment first.

| Environment | Evidence and reason | Proposed treatment |
|---|---|---|
| MiniHack | Hard Boxoban seed 0 needs **104 legal moves**, independently established by A* and exhaustive single-action BFS; the original **100-action** game truncates at zero. This is an upstream-budget constraint, not adapter-induced failure. | Retain the case in the full oracle suite outside the sample with an approved oracle exception. The alternative [upstream budget PR #70](https://github.com/balrog-ai/BALROG/pull/70) would change all ten Boxoban cases symmetrically. Its separate 40/40 result is not evidence for the original limit. |
| Crafter | V45 completes **40/40 native games**, **10/10 fresh Harbor games**, and **10/10 saved-result regrades** at full score. It uses privileged reference access; all ten fresh-game replays diverged and grading used protected native state. | Accept the V45 oracle-only approach, then package/integrate it reproducibly. Separately approve native-state scoring when replay diverges. Both model agents retain the original public text interface. |
| NLE | The scorer ignores native ascension and its implemented keys have a ceiling of about **0.8068**. Separately, none of our five AutoAscend v2 runs descended or ascended. | Preserve fractional progression and request acceptance of partial references. A scorer correction must be shared between sides; it would not supply the missing winning trajectories. |

Detailed evidence: [MiniHack](../docs/minihack_seed_and_budget_review.md), [Crafter V45](../docs/crafter_v45_validation.md), [Crafter scoring](../docs/crafter_scoring_review.md), [NLE scoring](../docs/nle_scoring_review.md), [NLE controller](../docs/nle_autoascend_v2_validation.md). The [canonical migrated run](../docs/separate_verifier_full_validation.md) remains 239 full-score references plus 16 diagnostics; newer V45 evidence does not rewrite that completed run.
