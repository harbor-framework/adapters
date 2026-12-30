# Validation evidence

The 25 games are pinned by version in `games.json`. The manifest records SHA-256
digests of the game sources, metadata, engine files and the adapted runtime.
The vendored engine's original upstream commit is unknown. Model parity awaits
agreement on the runner, model, metric and budgets. Sixteen games have no bundled
winning trajectory.

## Reproduce

Run from `src/arc-agi-3` with Docker Compose v2, Python 3.12+ and uv.

```bash
uv sync --locked
uv run pytest tests -q --junitxml=validation/local-tests.xml
(cd ../.. && python3 scripts/validate_adapter.py src/arc-agi-3)
uv tool install 'harbor==0.32.0'
uv run arc-agi-3 --output-dir datasets/oracle9 --task-ids \
  ar25-0c556536 cd82-fb555c5d cn04-2fe56bfb ft09-0d8bbf25 \
  lp85-305b61c3 m0r0-492f87ba sb26-7fbdac44 sc25-635fd71a tu93-0768757b
uv run arc-agi-3 --output-dir datasets/all25
harbor run -p datasets/oracle9/cd82-fb555c5d -a oracle
harbor run -c validation/oracle9.yaml
harbor run -c validation/nop25.yaml
```

Use a fresh output directory for each generation. The oracle fixtures contain only
game actions and coordinates from historical successful runs. A win establishes
that the trajectory solves that pinned game. Reset handling and first-reach level
accounting are inherited from the original adapter.

## Scoring and metadata provenance

On April 14, 2026 ARC Prize raised the per-level efficiency limit to 1.15 and
adopted the median human action count for each level. This verifier applies the
squared baseline/action ratio capped at 1.15, awards zero for zero actions, and
caps the weighted game mean at the share of total weight with positive scores.
For `cd82-fb555c5d` the baselines are `[41,8,30,21,19,17]` and the replay takes
`[47,32,36,28,18,16]` actions. Its four-decimal efficiency changes from 0.7723
to 0.8364 under the revised aggregation. [Official changelog](https://docs.arcprize.org/community/changelog) · [Toolkit scorecard](https://github.com/arcprize/ARC-AGI/blob/f2e6fee26aba92243cf768a01c8e9f08b8579a31/arc_agi/scorecard.py)

The local scan covered Documents, Downloads and Desktop. The remote scan covered
readable ARC source trees, game data, generated task sets and the earlier Harbor
migration under the test account. Candidates were matched by full game ID and
compared by embedded download date and action array. The tracked toolkit contains
its scorecard and synthetic test metadata. Across 577 local files and 268 distinct
remote paths for these nine IDs, every embedded date and baseline array matched
its March pin. The scan excluded unrelated traces and inaccessible paths.

Nine same-version metadata files still use the March snapshot pending comparison
with a refreshed official download. Dates below are the embedded UTC
`date_downloaded` values. Filesystem copy times do not establish provenance.

| Download date | Pinned game IDs |
| --- | --- |
| 2026-03-24 | `ft09-0d8bbf25`, `ls20-9607627b` |
| 2026-03-25 | `bp35-0a0ad940`, `cd82-fb555c5d`, `g50t-5849a774`, `lf52-271a04aa`, `sb26-7fbdac44`, `tr87-cd924810`, `wa30-ee6fef47` |

## Local checks

The [JUnit report](local-tests.xml) covers all 25 HTTP runtimes, all nine winning
replays, generated Docker assets, the collect hook, snapshot grading, invalid
evidence and reward boundaries. All 62 tests passed. New task trees generated on
macOS matched the Linux Docker inputs byte-for-byte across all 25 game IDs.
The [full structure report](structural-validation.txt) records 28 passes, one
error for missing measured `parity_experiment.json` and one warning for the
unknown `parity_costs`. The reward path check passes.

## Harbor 0.32.0 Docker results

The December 30 run used Docker 26.1.3, Compose 2.27.0 and Harbor 0.32.0 from
PyPI in an isolated Python 3.13.17 environment. Each trial used the generated
Dockerfiles and default automatic mounting (off). The standalone verifier had
`network_mode = "no-network"`. Both game artifacts were collected successfully
in all 38 trials. Model API calls and trial exceptions both totaled zero.

| Game | Actions | Score | Win | Efficiency |
| --- | ---: | ---: | ---: | ---: |
| ar25-0c556536 | 455 | 8 | 1 | 1.0000 |
| cd82-fb555c5d | 177 | 6 | 1 | 0.8364 |
| cn04-2fe56bfb | 2651 | 6 | 1 | 0.7210 |
| ft09-0d8bbf25 | 216 | 6 | 1 | 0.7369 |
| lp85-305b61c3 | 348 | 8 | 1 | 0.8788 |
| m0r0-492f87ba | 438 | 6 | 1 | 1.0000 |
| sb26-7fbdac44 | 1056 | 8 | 1 | 0.4142 |
| sc25-635fd71a | 836 | 6 | 1 | 0.2446 |
| tu93-0768757b | 449 | 9 | 1 | 0.6918 |

The first standalone run, `cd82-fb555c5d__qiVAigK`, also won in 177 actions with
score 6 and efficiency 0.8364. All 25 no-op trials recorded zero actions, zero
levels, zero wins and zero efficiency. The representative no-op trial was
`cd82-fb555c5d__eHPTwnH`.

### Conflicting agent output

In `cd82-fb555c5d__3m9ozxK` the main container published a file claiming
`state=win` and `levels_completed=6`. The separate verifier read the game
sidecar's snapshot (`not_finished`, zero levels and zero actions), returning
`score=0`, `is_win=0`, `efficiency=0.0`. The artifact manifest records each
source service. This control exercised file provenance. A live HTTP impersonation
via `/etc/hosts` was not run.

### Two concurrent games

The `concurrent` job used `-n 2` with the two generated tasks. Each trial's
`artifacts/logs/game/action_log.jsonl` contained only its own game ID. Row counts
include the initial observation.

| Trial | Actions | JSONL rows | Log SHA-256 |
| --- | ---: | ---: | --- |
| `cd82-fb555c5d__vPp8VSQ` | 177 | 178 | `f2f00ec743c9dd451b92ee028d2a6487d17c8588f8d055ee5527bc8c76351135` |
| `ft09-0d8bbf25__wtAfpMy` | 216 | 217 | `a2cd813f92519c110ea8f5fc4f545a9d8fd835bfc493015b6dcc8cc085c7bfbf` |

Docker inspection recorded an empty mount list for both game containers.
The host's existing `/game` directory and its two files retained their inodes,
sizes and modification/change times. Both file hashes matched before and after
the runs.

[Per-trial measurements and host evidence](docker-results.json) include trial
names, times, task checksums, raw rewards, state, per-level action counts and
SHA-256 digests of the result, action log and snapshot. The October checks used
the old scoring rule and are available in the [previous validation snapshot](https://github.com/harbor-framework/adapters/pull/60/commits/3706c88e5463d5d7d597e10b828663f29e96d3a3).
