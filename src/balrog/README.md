# BALROG Adapter

## Overview

This adapter generates **255 fixed text-only episodes across all six BALROG environments**, covering the 58 task types in the pinned upstream configuration. Task families, seeds and native action budgets are fixed before evaluation. This is a reproducible selection of upstream episodes, not an official fixed upstream test set.

**Draft.** In the [full Harbor 0.27.0 run](docs/review_validation.md), all 255 trials were graded. 240 earned full reward and 15 earned partial credit. The [review validation](docs/review_validation.md) distinguishes new checks from archived runs. Paid parity and the standard CLI evaluation are pending.

## What is BALROG?

[BALROG](https://github.com/balrog-ai/BALROG) evaluates language and vision-language agents through interactive games. This adapter preserves the text observations, native instructions, action handling, stopping rules and progression metric of its pinned text-only configuration.

| Environment | Task types | Fixed seeds per type | Episodes | Native action budget |
|-------------|------------|----------------------|----------|----------------------|
| BabyAI | 5 | 0–9 | 50 | 64 or 128 |
| Baba Is AI | 40 | 0–2 | 120 | 100 |
| TextWorld | 3 | 0–9 | 30 | 80 |
| Crafter | 1 | 0–9 | 10 | 2,000 |
| NetHack / NLE | 1 | 0–4 | 5 | 100,000; native no-progress timeout 150 |
| MiniHack | 8 | 0–4 | 40 | 100 |
| Total | 58 | Predetermined | 255 | Environment-specific |

Each environment retains its original progression metric. Crafter and NetHack award fractional progress; TextWorld can also award partial progress at its native limit. Raw step rewards are recorded separately and never replace progression. BALROG's overall metric gives each of the six environment means weight `1/6`. A flat mean across 255 Harbor trials is not that overall metric.

The source pins are BALROG `b7afe79e3e4265811cfa985ed7c95c4d1a11e3f5`, Minigrid `cf73dd148e51276bd675a37e3bfb0bf2b42329b2`, Baba Is AI `40ae1b29dbc67f2ecea06cc161ed5ca51719e5e3`, TextWorld `1d56f4765e7b28f04a68eff0bce5a6fe6ecd1a9f`, MiniHack `3ecb6da4eadcac7a4dbc5f8e801ccf636e34d7ec`, and the additional asset revisions recorded in `src/balrog/fixtures/runtime_sources.json`. `suite_scope.json` fixes the original task families, source revisions and budgets. The per-environment manifests record every selected episode and reference status; BabyAI retains the filename `manifest.json`.

BabyAI covers `goto`, `pickup`, `open`, `putnext` and `pick_up_seq_go_to` under `BabyAI-MixedTrainLocal-v0/`, with the original `num_dists: 0`. Upstream normally samples fresh seeds. The frozen seeds here allow native and Harbor runs to encounter identical instances; other seeds and image/VLM evaluation are outside this adaptation.

## Adapter Features

- Stable names such as `balrog/babyai-goto-seed-0` and `balrog/babaisai-two-room-make-wall-win-seed-2`. Episode manifests freeze initial-observation hashes and budgets, plus missions where the environment provides them.
- A separate game service owns the simulator, assets and action history. Agents use `game observe` and `game act "ACTION"`; reading observations does not advance the game. There is no public reset or scoring endpoint.
- Oracle and diagnostic trajectories use the same public action endpoint. `solution/reference_status.json` distinguishes complete oracles from partial or zero-score diagnostics. A Harbor run using the `oracle` agent does not itself establish a full-score oracle.
- A collect hook inside the trusted game service authenticates locally, finalizes the episode and attempts independent replay in a fresh native environment. It exports `/var/lib/balrog/result.json`; Harbor collects this artifact explicitly from `service = "game"` before stopping the original environment. A separate verifier container checks the saved evidence and frozen task identity, then writes native progression to `/logs/verifier/reward.json`. The verifier does not contact a live game or receive the result token.
- Replay must match for five environments. Crafter's original simulator can diverge despite identical seeds and actions; only that known divergence permits the isolated live game's score, explicitly marked `replay_verified: false` and `scoring_mode: authoritative_native_state`, with a divergence diagnostic. The migration preserves these native scoring and replay rules. Missing artifacts, invalid schemas, task-identity mismatches and simulator or initial-state failures produce no reward file.
- Source archives and asset hashes are checked before generation. The agent's running filesystem exposes the upstream agent/prompt/client code and public configuration. Private episode data, game state, level assets and solutions are not copied into the agent container. There is no shared game filesystem or mounted Docker socket.

The `balrog-native` Harbor bridge reuses the upstream `AgentFactory`, `naive` agent, prompt builder and API client. The original-side runner invokes the unmodified upstream `Evaluator.run_episode`; the Harbor side obtains the same native instructions and observations over HTTP. Harbor shell instructions are not added to model prompts. The bridge obtains the full task ID from the game service, so truncated Harbor trial directory names cannot alter episode identity. Raw model prompts, completions, token usage and trajectory artifacts are retained. Only the `naive` text-only agent has been validated by the offline integration tests; CoT and robust variants are rejected.

## Generated Task Structure

```text
balrog-six-games/
├── babyai-goto-seed-0/
│   ├── task.toml
│   ├── instruction.md
│   ├── environment/
│   │   ├── Dockerfile
│   │   ├── Dockerfile.game
│   │   ├── docker-compose.yaml
│   │   ├── episode.json
│   │   ├── game_server.py
│   │   ├── export_result.py
│   │   ├── play.py
│   │   ├── requirements-agent.lock
│   │   └── vendor/                 # Required pinned source/asset archives
│   ├── solution/
│   │   ├── solve.sh
│   │   ├── replay_oracle.py
│   │   ├── oracle_actions.json     # May contain a diagnostic reference
│   │   └── reference_status.json
│   └── tests/
│       ├── Dockerfile             # Dedicated verifier image
│       ├── task_config.json       # Frozen expected episode identity
│       ├── test.sh
│       └── verifier.py
├── babaisai-two-room-make-wall-win-seed-0/
├── textworld-treasure-hunter-seed-0/
└── ... 252 other fixed episodes
```

The game sidecar creates a private credential at startup. The dataset contains no live result token. The game, agent and separate verifier have independent filesystems. The agent sees a random per-session identifier. The trusted artifact binds it to the canonical task and seed.

## Run Evaluation / Harness

Registry execution is unavailable: no adaptation has been published to the registry. After local generation, run from the adapters repository root:

```bash
# One environment's complete reference run.
harbor run -p datasets/balrog-textworld -a oracle --ek auto_mounting=false -o jobs --job-name textworld-reference -n 2
uv run --project src/balrog python src/balrog/scripts/check_suite_reference.py --dataset datasets/balrog-textworld --job jobs/textworld-reference --output jobs/textworld-reference-check.json

# All six environments, including partial diagnostic references.
harbor run -c src/balrog/run_balrog.yaml

# Independent no-interaction control for the original BabyAI smoke episode.
harbor run -p datasets/balrog-six-games/babyai-goto-seed-0 -a nop --ek auto_mounting=false -o jobs --job-name babyai-nop -n 1
```


Use a fresh job name for each attempt. The reference checker validates task identity, native progression, transitions, replay, exceptions and reward validity. The [full run](docs/review_validation.md) scored **0.68744754** with equal environment weights. All 255 replays matched, with zero errors and retries. Of the 15 partial references, 14 stopped before the end of the episode. See [per-task results](docs/full_oracle_tasks.csv) and the [old 239/255 baseline](docs/separate_verifier_full_validation.md).

| Environment | References | Evidence |
|---|---|---|
| BabyAI | 50 full | Expert actions. `babyai-goto-seed-0` scored 1 with the oracle and 0 with nop. |
| Baba Is AI | 120 full | Native navigation and search |
| TextWorld | 30 full | Compiled games and walkthroughs |
| MiniHack | 40 full | Includes ten regenerated Boxoban solutions of 30–76 moves |
| Crafter | 10 partial | Public action traces score 2/22. [Privileged V45](docs/crafter_v45_validation.md) reached 22/22 in 40 native games, 10 Harbor games and 10 saved regrades. All ten long replays diverged. |
| NetHack | 5 partial | [AutoAscend v2](docs/nle_autoascend_v2_validation.md) action traces, 49,451 actions in total, mean progression 0.03377615. Four stop at the research cap and one ends in starvation. |

The [migration checks](docs/separate_verifier.md) also include 64 wrong turns scoring 0 and an independent regrade scoring 1. Historical fixtures used by `scripts/build_validation_bundle.py --check --historical` are archived under `docs/historical/`.

### Scoring

The separate verifier writes numeric `reward` (native progression), `environment_id` (BabyAI, Baba, TextWorld, Crafter, NLE, MiniHack in order from 0 to 5), and `episode_complete` (0 or 1). The [dataset metric](src/balrog/metric.py) averages within games and then weights each game by 1/6. Partial diagnostic references retain the native score. Formal analysis rejects incomplete episodes. A running or filtered job may only have some games, so check task coverage separately. Harbor 0.27 loads the packaged metric through the dataset file reference. For local directories use the explicit `uv-script` metric in `run_balrog.yaml`. The default flat task mean is unsuitable for comparing BALROG scores.

## Usage: Create Task Directories

The following commands assume sibling `BALROG`, `minigrid-source` and `adapters` checkouts. From `adapters/src/balrog`, prepare the additional pinned archives and generate all cases:

```bash
uv sync
uv run python scripts/prepare_babaisai_sources.py --assets-dir ../../../benchmark-assets
uv run python scripts/prepare_textworld_sources.py --assets-dir ../../../benchmark-assets
uv run python scripts/prepare_nle_sources.py --output-dir ../../../benchmark-assets
uv run balrog --environments all --split full --output-dir ../../datasets/balrog-six-games --benchmark-source ../../../BALROG --minigrid-source ../../../minigrid-source --assets-dir ../../../benchmark-assets
```

Initial source preparation needs Git and network access; none of these commands calls a model. Use `--environments babyai`, `babaisai`, `textworld`, `crafter`, `nle`, or `minihack` to generate individual environments. Omitting the flag selects all six environments. Do not drop unsuccessful or unresolved references from a generated split.

| Split | Selection within the requested environments |
|-------|---------------------------------------------|
| `full` | All predetermined cases; 255 with `--environments all` |
| `parity` | 25 fixed cases with `--environments all`, see the linked sample |
| `sanity` | Seed 0 for every task family; 58 with `--environments all` |

`--task-ids` selects within the split; `--limit` then takes the first N selected cases in manifest order. `--limit 0` generates nothing. Existing task directories require `--overwrite`; all destinations are preflighted and output paths through symlinks or junctions are rejected. Generation archives the pinned Git commits rather than working-tree changes and checks additional source/asset SHA256 values before writing tasks.

For example, generate a separate TextWorld dataset for the reference command above, or the BabyAI sanity split:

```bash
uv run balrog --environments textworld --output-dir ../../datasets/balrog-textworld --benchmark-source ../../../BALROG --assets-dir ../../../benchmark-assets
uv run balrog --environments babyai --split sanity --output-dir ../../datasets/balrog-babyai-sanity --benchmark-source ../../../BALROG --minigrid-source ../../../minigrid-source
```

The pinned Harbor 0.27.0 interpreter can prepare an unpublished `dataset.toml` from the adapters repository root:

```bash
HARBOR_PYTHON src/balrog/scripts/write_dataset_manifest.py --dataset datasets/balrog-six-games --environments all --name balrog/six-games
```

Replace `HARBOR_PYTHON` with that interpreter's executable path. The script checks exact split coverage and task names, then computes Harbor task digests. This does not publish or register the dataset. Regenerate the manifest after changing generated tasks.

## Comparison with Original Benchmark (Parity)

**Formal parity runs are pending.** `parity_experiment.json` remains `[]`; metadata records zero parity tasks, zero registry tasks and `$0` parity cost. No API key is required for the generation and reference validation above.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| Not run | Not confirmed | Native progression; equal environment weights overall | 0 | 0 | N/A | N/A |

The [proposal](parity/proposal.md) covers [25 fixed episodes](src/balrog/fixtures/parity_ids.json) per side and round. Both sides use the pinned naive agent and the same 2077ai profile. [Earlier Docker diagnostics](parity/sanity-dec11.md) used mixed decoding profiles and contribute no formal scores.

From the repository root, use the locked Harbor interpreter to prepare the full proposed subset without reading credentials or calling a model.

```bash
HARBOR_PYTHON src/balrog/scripts/prepare_parity.py --split parity --output-dir parity-experiments/balrog/prepared --benchmark-source ../BALROG --minigrid-source ../minigrid-source --assets-dir ../benchmark-assets
HARBOR_PYTHON src/balrog/scripts/run_attempts.py --dataset parity-experiments/balrog/prepared/datasets/minihack --environment minihack --side native --round 1 --root parity-experiments/balrog/formal
```

For the separate Docker CLI check, generate the agreed short-task IDs with `--docker-cli --split parity --task-ids ...`. This enables agent-phase egress control and uses loopback for the shared Docker network namespace. Test model routing and egress before a paid CLI run. Do not use this variant on Daytona Compose.

## Notes & Caveats

- Full-score oracle gaps remain visible. Crafter's ten canonical fixtures still score `2/22`; the separate V45 privileged reference has not been promoted into them. NetHack's pinned `Progress.update` checks only `Xp:*` and `Dlvl:*` achievement entries; the largest value reachable through those lookups is approximately `0.8067964442444019`, and the ascension entry with value 1 is not used. The adapter preserves this scorer without rescaling or synthetic wins. See [`docs/nle_scoring_review.md`](docs/nle_scoring_review.md); any scoring fix or exception to the full-oracle requirement needs maintainer agreement.
- TextWorld runs the original compiled games and metadata with recorded hashes. Its 80-step native budget remains unchanged even where an original prompt says 25 or 40. Cooking seeds 1 and 8 use shorter valid action tapes that remove redundant walkthrough commands; provenance retains the original and selected tapes. Partial progression at native timeout is preserved.
- Baba's original YOU-break behavior resets the puzzle and embeds PIL/lambda memory addresses in the returned text. Only those two known address positions are normalized in audit hashes. Model-facing text, reset semantics, actions, rewards and state remain unchanged; arbitrary hexadecimal text is not removed. Oracles do not exploit the reset shortcut.
- Crafter seeds are fixed at construction because its inherited `gym.seed()` does not reseed the world generator. Native and Harbor runs use identical constructor kwargs. However, the upstream world's sets contain objects hashed by identity, so identical random choices can select different creatures when set order differs. Long native-only replays have reproduced this divergence. The adapter does not sort or patch those sets. Crafter's explicitly disclosed authoritative-state scoring path needs maintainer review; its short reference replay successes do not prove determinism. See [`docs/crafter_scoring_review.md`](docs/crafter_scoring_review.md).
- MiniHack uses the pinned maps and sorts filenames before loading Boxoban levels. This single shared runtime patch fixes filesystem-dependent selection. Reset still seeds Python and NumPy after construction. The old Hard seed 0 proof applied to `000.txt` level 245. The sorted loader picks `001.txt` level 577 and solves it in 49 moves. All 100-action budgets remain unchanged. See [reproduction details](docs/review_validation.md).
- NetHack and MiniHack fix the game calendar at 2026-11-22 12:00 UTC for moon phase and time-of-day effects. Both execution paths and replay use the same library shim. Real elapsed time, network timeouts and logging retain the system clock.
- Native BALROG has no wall-clock episode deadline. The proposed infrastructure limits in seconds are BabyAI 1,800, Baba 7,200, TextWorld 3,600, Crafter 14,400, NLE 43,200 and MiniHack 3,600. Generated agent timeouts include 120 extra seconds for log retrieval. The NLE cap cannot guarantee 100,000 actions. Harbor may grade partial progress after an external timeout. Exclude those trials from formal comparisons even if Harbor labels their reward valid.
- Both model runners use a 60-second SDK request timeout and up to three upstream attempts. TextWorld may lose progress if the agent stops before the episode ends.
- All six games have complete Python dependency versions and artifact hashes, Debian package versions from a dated snapshot, pinned source archives and a digest-pinned base image. Installation disables dependency resolution and isolated build dependency fetching; the runtime guard rejects package or OS drift. These locks target CPython 3.10 on Linux x86_64. Source builds are version-locked, not claimed to produce byte-identical wheels. See the [preparation report](docs/parity_preparation.md) for clean-build evidence and the disclosed Baba Is AI metadata correction.
- Only the game service receives the local result token. Its collect hook uses that token to export finalized evidence, which Harbor transfers to the dedicated verifier; model agents cannot write the game artifact or access the verifier's reward directory. Source preparation and container builds require network access for pinned public inputs; reference and offline tests need no model credentials. This is not evidence of isolation on an untested platform.
- The original one-episode BabyAI fixtures and `scripts/check_smoke.py` remain for historical reproduction. Multi-environment reference checks use `check_suite_reference.py`; the BabyAI full-oracle checker remains available for its 50-case scope.
- Empty parity results, incomplete oracle coverage, unresolved exception handling, untested Daytona execution and unpublished artifacts prevent a Ready for Review claim. The submission validator rejects the intentionally empty parity array; this is an outstanding requirement, not a passing acceptance check. A Draft/WIP PR requests feedback and does not waive those requirements.
- The submission validator also warns that `test.sh` does not contain a direct reward-file write, because it invokes `verifier.py`; that verifier writes `/logs/verifier/reward.json` only after a valid protected result. A separate adapter-name warning follows from the empty parity array. These warnings are disclosed alongside the actual runtime evidence, rather than presented as a clean validator pass.

## Installation / Prerequisites

Install Git, [uv](https://docs.astral.sh/uv/), Docker with Linux containers and Compose, and the hash-locked Harbor 0.27.0 host harness described above. The generator requires Python 3.12+; game and model-agent runtimes use pinned Python 3.10 Linux x86_64 images. Historical 255-task results retain their Harbor 0.26.0 provenance. From the parent workspace:

```bash
git clone https://github.com/balrog-ai/BALROG.git BALROG
git -C BALROG checkout b7afe79e3e4265811cfa985ed7c95c4d1a11e3f5
git clone https://github.com/BartekCupial/Minigrid.git minigrid-source
git -C minigrid-source checkout cf73dd148e51276bd675a37e3bfb0bf2b42329b2
cd adapters
uv venv --python 3.12 .venv-parity
# Linux path below; use .venv-parity/Scripts/python.exe on Windows.
uv pip sync --python .venv-parity/bin/python --require-hashes src/balrog/parity/requirements-harbor.lock
cd src/balrog
uv sync
```

The archive preparation scripts fetch the other pinned repositories/assets. The generator has no third-party Python runtime dependencies. Model launchers and dataset-manifest generation use a separate interpreter with Harbor installed. Do not install upstream BALROG into the generator environment: both packages are named `balrog`; upstream code is loaded separately in the runtime images. Initial builds may be substantial, especially TextWorld's native components.

## Troubleshooting

- **Docker unavailable:** start the daemon and check `docker info` and `docker compose version`. Windows must use Linux containers.
- **Windows encoding or verifier permissions:** enable `PYTHONUTF8=1` and use `auto_mounting=false`. A failed verifier ownership healthcheck is an infrastructure issue.
- **Source or asset mismatch:** check source commits and `runtime_sources.json` hashes, then rerun the matching preparation script. Generation does not silently change checkouts or accept a different asset archive.
- **Wrong task/split:** sanity means seed 0 for each selected family, totaling 58 only when all environments are selected. Use separate directories for full and sanity model runs.
- **Existing output:** use `--overwrite` only for generated tasks; use new evaluation job/output names to retain previous evidence. Regenerate task digests after changing tasks.
- **Startup/replay failure:** inspect game and verifier logs and confirm source/dependency pins. A missing reward file is an infrastructure error, not a zero-score task.
- **Missing collected result:** inspect the collect-hook log and artifact manifest. `/var/lib/balrog/result.json` must have been collected successfully from `service = "game"`. Harbor may only warn when collection fails; the verifier deliberately fails without a valid artifact. Regenerate old tasks to obtain the new configuration, exporter and verifier image together.
- **Unexpected partial oracle score:** inspect `solution/reference_status.json`. The ten Crafter and five NetHack diagnostic references are intentionally not complete oracles.
- **Model launcher refusal:** replace the placeholder only with the agreed exact model ID, configure credentials, and check native budgets against process and model-call limits. A dry-run does not test provider availability or quota.
- **Harbor import error:** select the interpreter that actually contains Harbor with `--harbor-python`; the generator environment is independent.

## Citation

```bibtex
@article{paglieri2024balrog,
  title={Benchmarking Agentic LLM and VLM Reasoning On Games},
  author={Paglieri, Davide and Cupia{\l}, Bart{\l}omiej and Coward, Sam and Piterbarg, Ulyana and Wo{\l}czyk, Maciej and Khan, Akbir and Pignatelli, Eduardo and Kuci{\'n}ski, {\L}ukasz and Pinto, Lerrel and Fergus, Rob and Foerster, Jakob Nicolaus and Parker-Holder, Jack and Rockt{\"a}schel, Tim},
  journal={arXiv preprint arXiv:2411.13543},
  year={2024}
}
```

## Authors & Contributions

BALROG and the BabyAI/Minigrid, Baba Is AI, TextWorld, Crafter, NetHack/NLE and MiniHack projects retain credit for their original implementations and assets. Generated tasks attribute the benchmark authors. Adapter: QYechang (`qiyechang@gmail.com`), covering fixed-case generation, container integration, reference planning/replay, verification and parity tooling. BabyAI uses its native expert; Baba and MiniHack use native-action search/navigation solutions; TextWorld uses validated walkthroughs; Crafter and NetHack currently provide diagnostics. No live model-parity contribution is claimed before those experiments are completed.
