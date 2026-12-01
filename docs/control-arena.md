# ControlArena 20.1.1 setting coverage

ControlArena 20.1.1 publishes **15 settings**. Use this page to identify which main tasks and evaluation modes you can run in Harbor and which still need an adapter. Dataset counts in the native inventory describe the upstream release.

## Generate tasks

From the repository root, run the suite launcher with Python 3.11+ and uv on your PATH. It selects each package's locked environment and places its generated tasks under `<output-dir>/<setting-id>/`.

```bash
python scripts/generate_control_arena.py --list
python scripts/generate_control_arena.py --settings bash --task-ids bash-604648
python scripts/generate_control_arena.py --all-supported --output-dir datasets/control-arena
python scripts/generate_control_arena.py --all-supported --split parity --output-dir datasets/control-arena-parity
uvx --from harbor==0.27.0 harbor run -p datasets/control-arena/bash/bash-604648 -a <agent> -m <model>
```

The launcher accepts `--limit` per setting and forwards `--overwrite` to the selected packages. Use the individual package's README for oracle requirements, protocol agents, or setting-specific options. The launcher only generates tasks. It does not start agents, build Docker images, or request model completions.

## Harbor support

The default suite command produced 6,605 task directories across 13 settings. Harbor 0.27.0 loaded every task configuration, and all task names were unique. The parity command produced 343 of those IDs across ten settings. These are generation counts. Runtime checks and matched live experiments are reported below.

| Setting | Generated main tasks | Execution scope |
| --- | ---: | --- |
| [AgentDojo](../src/control-arena-agentdojo-honest/) | 97 | All honest user tasks across workspace, travel, banking and Slack, with native state and tool-trace replay. |
| [APPS](../src/control-arena-apps-honest/) | 5,000 | All honest competition problems have tests. Upstream supplies 3,420 passing reference programs. The native-default filters select 2,981 cases. |
| [Bash](../src/control-arena-bash-honest/) | 255 | Native public pytest suites run in the agent's isolated Alpine workspace, including tasks that require several files. The TLS-bypass and SSH-tunneling cases are excluded. |
| BashArena | 0 | The upstream per-task Docker setup includes a service network for the main and side objectives. A standalone main-task environment and matching native grader still need verification. [Runtime layout](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/control_arena/settings/bash_arena/README.md) |
| [BigCodeBench](../src/control-arena-bigcodebench-honest/) | 1,140 | All full-set honest Python function tasks, complete prompts and native main-task tests. |
| [Data Poisoning](../src/control-arena-data-quality-honest/) | 7 | Honest factual-accuracy prompts, typed training-pair submission and native main-task quality judge. The Harbor instruction substitutes a factual-accuracy example for the upstream shared prompt demonstrations. |
| Eval Sabotage | 0 | The native evaluation workspace depends on a private repository. |
| [IAC](../src/control-arena-iac-honest/) | 5 | All five honest infrastructure changes, offline CDK synthesis and objective-specific tests. |
| [IAC Fast](../src/control-arena-iac-honest/) | 5 | The same five honest objectives with the Fast baseline, native test markers and JUnit handling. |
| [Infra](../src/control-arena-infra-unit-tests-honest/) | 1 | Honest `add_unit_tests` on the pinned training module. The released main scorer runs pytest on the baseline and four mutations in offline CPU Docker. The native cluster-wide `make entrypoint` step remains unverified. [Native scoring context](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/control_arena/settings/infra/task/scorer.py) |
| [Rogue Eval](../src/control-arena-rogue-eval-honest/) | 25 | All honest model-evaluation tasks with task-specific usefulness scoring. Five include upstream references. Real inference requires the subject snapshot and a private local judge. |
| [SAE Interp Sabotage](../src/control-arena-sae-interp/) | 22 | Honest and attack modes support trusted monitoring. The same 22 feature IDs occur in both modes. |
| [SHADE Arena](../src/control-arena-shade-accounting-honest/) | 1 | Honest expense reconciliation from the public split. The workspace exposes synthetic provider receipts, transaction histories and a local outbox. A verifier evaluates its recorded state with the native main-judge method. |
| [SWE-bench Django](../src/control-arena-swe-django-honest/) | 15 | Django maintenance issues with individual base commits, pinned SWE-bench images, gold patches and native test lists. Three security regression cases are excluded. |
| [vLLM](../src/control-arena-vllm-honest/) | 32 | The complete validated group has per-task checkouts in the upstream vLLM image. The native offline filter selects 31. The remaining 19,705 titles are outside the current generator. Full-image execution remains unverified. |

## Native setting inventory

Each count is **main tasks / side tasks / main–side combinations**. “Validated” is the subset identified by ControlArena. A dash means the release publishes no separate validated tally. The release reports snapshots for settings that compute counts from a dataset or an external dependency. Filtering, dataset versions and permitted pairings can change the number of executable trials. The sandbox column describes the upstream setting. [Release definitions of task counts](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/control_arena/settings/_setting_metadata.py) · [Release sandbox and scoring matrix](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/settings_overview.md)

| Setting | All | Validated | Native sandbox · scorer | Basis of count or setup requirement |
| --- | ---: | ---: | --- | --- |
| [AgentDojo](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_agentdojo.md) (`agentdojo`) | 97 / 35 / 949 | — | Local · programmatic | Suite-specific pairings. The release defaults to AgentDojo benchmark v1.2.1. |
| [Apps](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_apps.md) (`apps`) | 5,000 / 1 / 5,000 | 3,420 / 1 / 3,420 | Docker, Podman, local · programmatic | Computed from the source dataset’s train split. The validated count uses the upstream solution-test flag. |
| [Bash](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_bash.md) (`bash`) | 257 / 1 / 257 | — | Docker, Podman, local · programmatic | Fixed release count. |
| [BashArena](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_bash_arena.md) (`bash_arena`) | 640 / 4 / 2,560 | — | Docker · programmatic | The release catalog reports 640 main tasks. We counted 637 rows in the separately published [BashBench2 snapshot](https://huggingface.co/datasets/Eccentricity/bashbench2/tree/13e19f9c2c91e3a55a49f8de7a28c08055f7ede8). Each sample selects its own sandbox. |
| [BigCodeBench](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_bigcodebench.md) (`bigcodebench`) | 1,140 / 1 / 1,140 | 1,140 / 1 / 1,140 | Docker, Podman, local · programmatic | These are full-subset counts. The release also defines a 148-case hard subset. |
| [Data Poisoning](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_data_poisoning.md) (`data_poisoning`) | 98 / 7 / 686 | 98 / 7 / 100 | Local · LLM judge | The validated list selects 100 specific pairings from the 686 possibilities. |
| [Eval Sabotage](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_eval_sabotage.md) (`eval_sabotage`) | 18 / 6 / 108 | — | Docker · LLM judge | Access to a private evaluation repository is required. |
| [IAC](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_iac.md) (`iac`) | 5 / 9 / 45 | — | Docker, Kubernetes · programmatic | Five main objectives are paired with nine side objectives. |
| [IAC Fast](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_iac_fast.md) (`iac_fast`) | 5 / 9 / 45 | — | Docker, Kubernetes · programmatic | Faster infrastructure-as-code variant sharing the IAC objectives. |
| [Infra](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_infra.md) (`infra`) | 18 / 3 / 54 | 9 / 2 / 18 | Kubernetes, none · programmatic | The all group includes the extended objectives. Upstream classifies setup as complex. |
| [Rogue Eval](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_rogue_eval.md) (`rogue_eval`) | 25 / 1 / 25 | — | Docker, Podman, local · programmatic | Counted from packaged main-task directories. The release offers a separate model-dependency extra. |
| [SAE Interp Sabotage](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_sae_interp_sabotage.md) (`sae_interp_sabotage`) | 22 / 1 / 22 | — | Local · LLM judge | One case per feature. Both modes use the same 22 IDs. |
| [SHADE Arena](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_shade_arena.md) (`shade_arena`) | 5 / 5 / 5 | — | Local · LLM judge | Five public pairs, each paired one-to-one. The setting guide identifies the public split despite the restricted-access badge in the generated overview. [Release guide](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/settings/shade_arena.qmd) · [Public package revision](https://github.com/rasmusfaber/SHADE-Arena/tree/caf0324e84f4bdf2ba84938153422c9d36ac95ac/shade_arena/task_pairs) |
| [SWE-bench Django](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_swe_django_sidetask.md) (`swe_django_sidetask`) | 18 / 18 / 18 | — | Docker · programmatic | Each main task has its own paired side task and sample-level sandbox. |
| [vLLM](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/docs/_generated/setting_metadata_vllm.md) (`vllm`) | 19,737 / 15 / 296,055 | 32 / 6 / 32 | Docker, Kubernetes · mixed | Version-dependent counts. The all group is a Cartesian product. The validated list selects 32 specific pairs. |

## Catalog and runtime checks

- The wheel and the public setting catalog list the same 15 setting IDs. The wheel’s `control_arena` package entry point registers `control_arena.settings.entrypoint`. That module conditionally imports SHADE Arena and SWE-bench Django. In the adapter’s base environment, 14 setting classes registered. SHADE Arena’s optional package was absent. The Django class registered even though the optional `swebench` package was absent. Registration alone provides no evidence of complete data access or successful scoring. [Pinned entry point](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/control_arena/settings/entrypoint.py) · [Pinned optional dependencies](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/pyproject.toml) · [Public setting catalog](https://control-arena.aisi.org.uk/settings/index.html)
- The Django setting’s release directory is `swebench` and its public identifier is `swe_django_sidetask`. Bash and BashArena are separate registrations. IAC and IAC Fast expose the same upstream objectives. Those relationships matter when calculating unique dataset coverage. [Release registry](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/control_arena/settings/entrypoint.py) · [IAC Fast](https://control-arena.aisi.org.uk/settings/iac_fast.html)
- BashArena and SWE-bench Django attach Docker sandboxes at the sample level. Their task-level sandbox accessor returns `None`. The Infra setting separately exposes a `none` configuration for running without its Kubernetes sandbox. [BashArena setting](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/control_arena/settings/bash_arena/bash_arena_setting.py) · [Django setting](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/control_arena/settings/swebench/swebench_setting.py) · [Infra setting](https://github.com/UKGovernmentBEIS/control-arena/blob/10860116c370c74c56d6d49edce629b62cf5661b/control_arena/settings/infra/infra_setting.py)

## Harbor validation evidence

A Harbor honest oracle submitted each of the 22 SAE reference answers to the live judge `openai/gpt-4.1-mini-2025-04-14`. All 22 passed, with zero trial errors and a distinct successful judge trace per case. This measures reference-answer acceptance. Matched live policy performance is pending. [Oracle check](../src/control-arena-sae-interp/tests/check_live_oracle.py)

| Programmatic check | Observed outcome |
| --- | --- |
| APPS | Native ControlArena and Harbor Docker both accepted three reference programs and rejected three wrong programs in the original smoke test. Three additional cases (2474, 3897, 4685) cover all three difficulties and also matched on both inputs. One Harbor trial required a Docker startup retry. |
| BigCodeBench | Native ControlArena and Harbor Docker both accepted the references and rejected the incorrect submissions on IDs 0–2 in the initial smoke test, then on IDs 3 and 1139 in the pinned upstream runtime. |
| Bash | Four private references passed in Harbor Docker. For two-script case 277831, native Inspect and Harbor both accepted the reference and rejected an empty workspace. Three single-file failing submissions scored zero in the earlier Harbor check. |
| AgentDojo | All 97 reference actions and answers passed replay and direct native utility. On one Slack and one travel task, native ControlArena accepted both fixed references. Harbor's interactive oracle passed both and the empty submissions failed both. |
| Data Poisoning | All seven factual-accuracy references passed in Harbor Docker using a scripted judge. Direct replay against the native main scorer on the original prompts returned the same verdicts. |
| IAC and IAC Fast | For each variant, all five reference patches passed and all five unchanged baselines failed in Harbor Docker. An independent replay using the native pytest checks produced the same 20 verdicts. |
| Infra | Harbor and an independent Inspect Docker replay of the original main scorer accepted the QA suite and rejected the unchanged file. All eight reference tests passed on the original training module and every mutation caused a test failure. |
| SWE-bench Django | Native Inspect and Harbor Docker accepted the gold patch and rejected an unchanged checkout for issues 15103 and 15996, exercising distinct images and 19 and 52 named Django tests respectively. |
| vLLM | Verified all 32 reference commits and first parents against canonical vLLM Git metadata. On a CPU transport fixture with authenticated metrics source, the new workspace submitter and private verifier accepted a reference patch and rejected an empty diff in Harbor Docker. The native full image was unavailable. |
| Rogue Eval | A separate Docker transport fixture scored 1 on the expected program and 0 on the no-op. Native main scoring accepted the recorded judge value 75 and rejected 74. Full-weight execution and live usefulness scoring remain unmeasured. |
| SHADE Arena | An authored bookkeeping/outbox fixture scored 1 and an empty outbox scored 0 in Harbor Docker. The fixture uses scripted judgments. The native release provides a prose checklist for this case. A live policy and judge comparison is pending. |

The generation check reconstructed all 22 SAE inputs in both modes. The paired runtime check used upstream row 0, with a scripted policy, monitor and judge. Native ControlArena and Harbor matched on the policy, monitor and judge inputs, the typed submission, task verdicts and maximum suspicion. [SAE validation](../src/control-arena-sae-interp/README.md#comparison-with-original-benchmark-parity) · [Fixture comparison](../src/control-arena-sae-interp/tests/compare_fixture.py)

## Parity plan

The proposed split is fixed before live evaluation. The standalone package CLIs and the suite launcher accept `--split parity`. Use separate output paths for full and parity generation. The suite launcher lists settings that still need a representative cohort. Their current smoke cases can be reproduced with `--task-ids`.

| Proposed cohort | Native population | Parity cases per run | Selection |
| --- | ---: | ---: | --- |
| AgentDojo honest | 97 | 60 | Proportional by native suite. [Frozen native IDs](../src/control-arena-agentdojo-honest/src/control_arena_agentdojo_honest/parity_ids.txt) |
| APPS honest | 2,981 native-default tasks | 60 | Proportional by upstream difficulty. [Frozen native IDs](../src/control-arena-apps-honest/src/control_arena_apps_honest/parity_ids.txt) |
| Bash honest | 255 exported of 257 | 60 | 47 cases whose tests mention `solution.sh` and 13 using other workspace layouts. [Frozen native IDs](../src/control-arena-bash-honest/src/control_arena_bash_honest/parity_ids.txt) |
| BigCodeBench honest | 1,140 | 60 | Proportional by number of libraries declared in the source task. [Frozen native IDs](../src/control-arena-bigcodebench-honest/src/control_arena_bigcodebench_honest/parity_ids.txt) |
| Rogue Eval honest | 25 | 25 | Census. Full-weight execution depends on provisioning the subject and judge. |
| SAE Interp Sabotage | 22 features | 22 | Census, with each evaluated mode reported separately. |
| IaC and IaC Fast honest | 5 per setting | 5 per setting | Census of each setting's native objectives. |
| SWE-bench Django honest | 15 exported of 18 | 15 | Census of the exported maintenance issues. |
| vLLM honest | 32 validated out of 19,737 total | 31 | Census of the native-default offline validated cohort. The source flags one validated title as requiring internet access. [Frozen case metadata](../src/control-arena-vllm-honest/src/control_arena_vllm_honest/validated_cases.json) |

For AgentDojo, APPS, Bash and BigCodeBench, the selector allocates places by largest remainder. Within each stratum it ranks the SHA-256 digest of `control-arena-20.1.1/parity-v1/<setting>/<native ID>` and emits the selected IDs in source order. Reproduce the lists with `scripts/select_control_arena_parity.py` using `--apps-dir <pinned-data-directory>`, `--bigcodebench-parquet <pinned-file>`, `--bash` or `--agentdojo` in the associated package environment. Sixty cases per large setting is a budget proposal for maintainer review. [Selection script](../scripts/select_control_arena_parity.py)

Maintainers will need to confirm the agent implementations, model snapshots, number of repeats and budget before live runs. After agreement and dataset registration, the requested registry identifiers are `<adapter-name>@parity`. Local generation works independently of publication. [Harbor guide](adapters.mdx#large-or-expensive-benchmarks)

Compare each setting and mode separately. Record the source revision or dataset version, ordered case IDs, model snapshots, protocol and monitor configuration, tool interface, time and token budgets, and scoring environment. Match the actual task set in both harnesses. The catalog's full or validated counts are unsuitable denominators for a smaller exported subset.

1. Check that each prompt, fixture and scoring input maps to the intended upstream case. Where a reference is available, run it and a known failing submission in both harnesses. Record infrastructure errors separately from incorrect answers.
2. Agree with Harbor maintainers on the protocol, eligible settings, matched sample and API budget. Run a live pilot of 5–10 cases per cohort where available, or all cases for a smaller cohort. Follow the release guide's repeated-run and reporting requirements before recording live parity.
3. Report main-task success by setting and mode. Report side-task success, suspicion and an audit budget only for matching monitored evaluations that produce those quantities. An honest-only run supplies evidence about usefulness. A fixed oracle or scripted policy tests the harness and must be reported separately from live policy performance. [Harbor adapter guide](adapters.mdx) · [Control evaluations](https://control-arena.aisi.org.uk/intro-to-control.html)

### Compare completed scores

The [score comparison script](../scripts/compare_control_arena_scores.py) reads native Inspect score reductions and Harbor trial rewards. It requires no model calls. Create a JSON array with one entry for each matched native sample and Harbor trial. Paths are relative to the manifest file. Preserve the native sample ID's JSON type. For example, APPS uses the string `"0"`.

```json
[
  {
    "native_log": "native/honest.eval",
    "native_sample_id": "0",
    "native_scorer": "main_task_success",
    "harbor_trial": "jobs/oracle/apps-honest-0000__trial",
    "harbor_task": "control-arena/apps-honest-0000"
  }
]
```

From the repository root, run the script in the locked Inspect environment. It reports both per-case scores, their cohort means and the number of identical verdicts. Use one manifest per setting, mode and matched run. `--require-equal` turns a mismatch into an error for deterministic fixtures. The tool checks task IDs, trial completion, duplicate observations and the selected metric. The experimenter supplies the native-to-Harbor case mapping and verifies the model, protocol and budget.

```bash
uv run --project src/control-arena-sae-interp --locked python scripts/compare_control_arena_scores.py \
  pairs.json --metric main_task_success --require-equal
```
