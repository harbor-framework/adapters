# BALROG review validation

## Full reference run on Harbor 0.27.0

All **255 trials** ran on one Docker host with separate verification, one attempt per task and five concurrent trials. Harbor recorded 240 full rewards, 15 partial rewards, no errors and no retries in 56m 38s. All 255 task digests matched the dataset manifest. All 54,145 actions matched the native reference checks and all fresh replays matched. No scoring fallback or model call was used.

[Summary and evidence hashes](full_oracle_summary.json) · [Per-task results and prior scores](full_oracle_tasks.csv) · [Historical Harbor 0.26.0 baseline](separate_verifier_full_validation.md)

| Environment | Graded | Full reward | Episode complete | Mean progression | Previous mean |
|---|---:|---:|---:|---:|---:|
| BabyAI | 50 | 50 | 50 | 1 | 1 |
| Baba Is AI | 120 | 120 | 120 | 1 | 1 |
| TextWorld | 30 | 30 | 30 | 1 | 1 |
| Crafter | 10 | 0 | 0 | 0.09090909 | 0.09090909 |
| NetHack | 5 | 0 | 1 | 0.03377615 | 0.00307845 |
| MiniHack | 40 | 40 | 40 | 1 | 0.975 |
| **Total / equally weighted mean** | **255** | **240** | **241** | **0.68744754** | **0.67816459** |

The score is the arithmetic mean of the six game means. The 14 unfinished references comprise ten public Crafter traces and four capped NetHack traces. NetHack seed 4 ended in starvation. The verifier retains the five NetHack and ten Crafter fractional rewards for diagnostic use. An incomplete model episode would be excluded from formal parity.

Only six scores changed relative to the archived run. Hard Boxoban seed 0 now selects a different map after sorting and all five NetHack traces changed to AutoAscend v2. Changes in the aggregate reflect those input changes. The table compares reference runs, not model performance.

To reproduce, generate all tasks as in the [README](../README.md) and use the pinned Harbor interpreter. The job used the local dataset metric, `auto_mounting=false` and no automatic retries. The checked-in YAML defaults to two concurrent trials. For the same concurrency as this run, use `-n 5`. From the repository root run

```bash
harbor run -c src/balrog/run_balrog.yaml -n 5 --job-name balrog-full
uv run --project src/balrog python src/balrog/scripts/check_suite_reference.py --dataset datasets/balrog-six-games --job jobs/balrog-full --output jobs/balrog-full-check.json
```

The summary's hashes identify the saved local job files. The CSV lists the task digest from each trial lock and the trial directory name. Raw logs and artifacts remain local.

## Earlier targeted checks

The [local results](review_validation.json) cover **49 distinct reference tasks** on Harbor 0.27.0 and local Linux Docker containers. They include task digests, job result hashes, the selected Boxoban maps and separate controls. No model calls were made. This is a targeted regression run on one host.

| Game | Distinct tasks checked | Full rewards | What was checked |
|---|---:|---:|---|
| MiniHack | 40 | 40 | All ten sorted Boxoban boards and all 30 other cases |
| NetHack | 5 | 0 | All AutoAscend v2 action tapes |
| BabyAI | 1 | 1 | GoTo seed 0 |
| Baba Is AI | 1 | 1 | GoTo Win seed 0 |
| TextWorld | 1 | 1 | Treasure Hunter seed 0 with the reduced archive |
| Crafter | 1 | 0 | Public seed 0 diagnostic, 2/22 |
| Total | 49 | 43 | All 49 matched their expected native transitions and game replay |

Run `scripts/check_suite_reference.py --dataset DATASET --job JOB --output REPORT` for each reference job. The checks require zero Harbor errors and retries. Job `tw01` supersedes the TextWorld row in `other01` after archive reduction. In a separate native Docker check all 30 TextWorld action tapes reached full score. Only one of these was rechecked end-to-end through Harbor with the final archive.

For `babyai-goto-seed-0` the Docker CLI network profile initially broke name resolution. With the corrected profile the oracle scored 1.0. A separate ordinary `nop` trial scored 0.0. Neither is a standard model agent evaluation. The local `uv-script` metric reported TextWorld 1.0 on its single-game job and omitted the overall score. Applying six equal environment weights to the **archived** 255 scores gave 0.67816459.

## Deterministic Boxoban selection

The pinned MiniHack loader concatenated files in filesystem order. Both execution paths now consume a [derived archive](../src/balrog/boxoban.py) that sorts filenames in `load_boxoban_levels` before parsing files. The patch verifies the upstream and modified Python file hashes, and the image checks the installed file. It preserves file contents, level order inside each file, the reset seed, the sampling algorithm and the 100-action limit. This is a disclosed change to the upstream runtime. Sorting the outer tar entries alone would leave directory enumeration unspecified.

The earlier 104-move bound applied to `hard/000.txt` level 245 in the old enumeration. With sorted filenames Hard seed 0 selects pooled index 1577, `hard/001.txt` level 577 (zero-based). Unit-move BFS finds a 49-action solution. The earlier budget concern in [upstream PR #70](https://github.com/balrog-ai/BALROG/pull/70) no longer requires a task exclusion or limit change for this selection.

| Seed | Hard actions | Medium train actions |
|---:|---:|---:|
| 0 | 49 | 65 |
| 1 | 45 | 42 |
| 2 | 30 | 76 |
| 3 | 63 | 40 |
| 4 | 76 | 60 |

A Python 3.10 game-image rebuild produced these lengths and verified each solution by fresh replay. The Harbor verifier then checked all ten regenerated cases. The initial observation hashes remain enforced on evaluated episodes. Regenerate all ten together when the loader or archives change. Discard old Boxoban results from comparisons across versions.

### Reproduction on an independent Linux host (pending)

From the adapter package root, generate the full dataset as described in the README, set `DATASET` to its absolute path, then use a fresh output directory. Run this on a second host to check for host-dependent differences.

```bash
ctx="$DATASET/minihack-boxoban-hard-v0-seed-0/environment"
out="$(mktemp -d)"
docker build --no-cache -f "$ctx/Dockerfile.game" -t balrog-sorted-check "$ctx"
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD/scripts/rebuild_boxoban.py:/app/rebuild.py:ro" \
  -v "$PWD/src/balrog/fixtures/minihack_manifest.json:/input.json:ro" \
  -v "$out:/out" balrog-sorted-check python /app/rebuild.py /input.json /out/rebuilt.json
python -c 'import json,sys; assert json.load(open(sys.argv[1])) == json.load(open(sys.argv[2]))' \
  src/balrog/fixtures/minihack_manifest.json "$out/rebuilt.json"
```

Recheck at least Hard and Medium seed 0 in Harbor. Compare the initial observation, recorded transitions and reward to the rebuilt fixture. A failure should stop evaluation until the source of the mismatch is identified.

## Remaining diagnostics and scope

- NetHack v2 matched 49,451 actions. Seeds 0–3 reached the controller cap of 10,000 and are marked incomplete. Seed 4 died at action 9,451. Mean progression was 0.03377615 with no ascensions. The controller cap does not replace the 100,000-action game limit. The proposed scorer change remains inactive.
- The privileged [Crafter V45 evaluation](crafter_v45_validation.md) remains separate. Its fallback-based results cannot establish public full-score oracles. The shipped ten Crafter references remain diagnostic.
- All 255 task directories and a dataset manifest were generated. All 25 proposed parity tasks matched the corresponding full-generation inputs byte for byte. The current **fixture inventory** is 240 full references and 15 diagnostics. The [historical 255-task run](separate_verifier_full_validation.md) used Harbor 0.26.0 and older fixtures. Its original manifest snapshots are under `historical/` for `scripts/build_validation_bundle.py --check --historical`.
- Pending work includes the independent host check, agreement on the [parity proposal](../parity/proposal.md), platform and remaining diagnostics, a standard CLI agent evaluation and formal paired runs. The proposal has no measured formal scores.
