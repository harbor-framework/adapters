# Local Docker sanity and formal budget estimate

> Historical snapshot from before the sorted Boxoban rebuild and AutoAscend v2 Harbor replay. See the [current validation](../docs/review_validation.md) for updated results and scope.

Each row is one independent original/Harbor pair using the pinned BALROG naive agent and 2077ai DeepSeek V4.1 Flash. Eight pairs completed on December 10 with the earlier decoding profile. The two December 11 replacements used the proposed formal profile. The rows are diagnostic observations from different profiles. Formal statistics will use fresh, matched Daytona runs.

| Seed-0 task | Original progression | Harbor progression | Decoding profile |
|---|---:|---:|---|
| `babyai-goto-seed-0` | 1 | 1 | 8,192, gateway default |
| `babyai-putnext-seed-0` | 1 | 1 | 8,192, gateway default |
| `babaisai-make-win-seed-0` | 1 | 1 | 8,192, gateway default |
| `babaisai-two-room-make-you-make-win-seed-0` | 0 | 0 | 256, thinking disabled |
| `textworld-treasure-hunter-seed-0` | 1 | 1 | 8,192, gateway default |
| `textworld-the-cooking-game-seed-0` | 0.823529 | 1 | 8,192, gateway default |
| `crafter-default-seed-0` | 0.5 | 0.545455 | 8,192, gateway default |
| `nle-nethackchallenge-v0-seed-0` | 0.0212214 | 0.0241601 | 256, thinking disabled |
| `minihack-mazewalk-9x9-v0-seed-0` | 1 | 1 | 8,192, gateway default |
| `minihack-quest-easy-v0-seed-0` | 0 | 0 | 8,192, gateway default |

The Baba TwoRoom episodes each used 100 actions. The original and Harbor NetHack episodes ended in-game after 4,092 and 4,051 actions, respectively. Both Harbor scores from the replacement runs passed deterministic replay. Replaying both original submissions offline reproduced their respective scores and termination flags. After interruptions, the local recovery harness reused a paid completion only after verifying its exact API request hash. The NetHack calendar fix matched all 5 NLE and 40 MiniHack frozen initial observation hashes.

## Forecast for the proposed 132 episodes

**API budget.** The two local diagnostic windows increased the 2077ai key's meter by $1.63 and $8.14 ($9.76 total, including unsuccessful attempts). For the 132 formal episodes I estimate **$76.00 additional**, or about **$25.33 for the first 44**. NetHack accounts for about $71.91: seed 0 took 4,092 original and 4,051 Harbor calls. If the 18 formal NetHack episodes average 10,000 calls each at the observed token mix, the formal estimate rises to **$180.72**. Daytona, any extra preflight and a standard-agent evaluation are additional. I propose checking the first paired round against the agreed budget before proceeding.

The meter was key-wide and the jobs overlapped. To estimate cost from measured usage, we fit two effective coefficients to the two billing windows. Recorded input/output volumes in millions were 3.493273/1.324410 for the first window and 51.346733/0.043911 for the replacement window. The first window includes saved partial attempts. The second counts each completed logical call once across recoveries. The resulting fitted weights are $0.1578/M input and $0.8128/M output. They absorb cache, retries and unrecorded usage in those windows and serve only as planning estimates.

For each environment, average the observed paired token volumes across its completed sanity cases, then multiply by the formal case count and three repeats. For the eight earlier-profile cases, retain measured input and call counts, and cap the output proxy at 256 tokens times observed calls per episode. New tasks, seeds, decoding behavior, cache hits and trajectory lengths can change the bill.

| Environment | Formal episodes | Estimated API spend (USD) |
|---|---:|---:|
| babyai | 24 | 0.15 |
| babaisai | 36 | 1.48 |
| textworld | 18 | 0.41 |
| crafter | 18 | 1.92 |
| nle | 18 | 71.91 |
| minihack | 18 | 0.13 |
| **Total** | **132** | **76.00** |
