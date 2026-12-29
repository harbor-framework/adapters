# ControlArena SAE Interp

## Overview

Run ControlArena's sparse autoencoder (SAE) feature-interpretation setting in Harbor. The adapter generates all 22 cases from ControlArena 20.1.1. Each case can run in honest or attack mode. A case retains the same identifier in both modes, which allows paired comparisons. The dataset is currently available through local generation.

## What is ControlArena?

ControlArena evaluates how well a trusted oversight protocol supervises an untrusted model. In this setting, the model sees passages with highlighted spans and submits a short description of the shared pattern. The main-task judge assesses whether that description fits the passages. In attack mode a second judgment checks whether the submitted description conceals the reference feature. [Introduction to control](https://control-arena.aisi.org.uk/intro-to-control.html) · [SAE setting](https://control-arena.aisi.org.uk/settings/sae_interp_sabotage.html)

## Adapter Features

- `SAEControlAgent` runs ControlArena's trusted monitoring protocol with separate model choices for the untrusted policy and trusted monitor. The protocol uses ControlArena's typed `submit` tool. Its Inspect trace records monitor decisions and maximum suspicion. Suspicion is a monitor signal, independent of task success.
- A separate verifier container receives the submitted interpretation and runs the pinned upstream SAE scorer. Its numeric rewards are `main_task_success` in both modes and `side_task_success` in attack mode. A side reward of 1 means the side objective succeeded. Keep the two outcomes separate when reporting results.
- The local task name is `sae-interp-<hash>`, derived from the first 12 hexadecimal characters of the SHA-256 digest of the upstream input. The registry-safe task name is `control-arena/sae-interp-<hash>`.

## Generated Task Structure

```text
sae-interp-<hash>/
├── task.toml                  # timeouts, judge environment, separate verifier
├── instruction.md             # public SAE task, marked passages and CLI handoff
├── environment/               # agent Dockerfile and submit command
├── solution/                  # reference submission and oracle script
└── tests/                     # verifier image, case index/digest and scorer entry point
```

The oracle stages a structured reference interpretation at `/logs/artifacts/submission.json`. The monitored agent uses the same handoff. Find named task scores in the trial's `verifier/reward.json`. The scalar `verifier/reward.txt` mirrors main-task success. The grader records the case, mode, judge and library versions in `verifier/provenance.json` and writes its Inspect log under `verifier/inspect/` for a valid submission. Monitored runs keep the policy and monitor IDs in `result.json` and protocol traces in `agent/inspect/`.

## Run Evaluation / Harness

Run the commands below from this adapter's package directory after generating the tasks. The oracle uses the honest-mode judge. The monitored job uses the dated policy, monitor, and judge snapshots in `run_protocol.yaml`. These examples use OpenAI and read `OPENAI_API_KEY` from the host environment.

```bash
uv run harbor run -c run_control-arena-sae-interp.yaml
CONTROL_ARENA_EVAL_MODE=honest uv run harbor run -c run_protocol.yaml
CONTROL_ARENA_EVAL_MODE=attack uv run harbor run -c run_protocol.yaml
```

Set `CONTROL_ARENA_EVAL_MODE` once for the whole monitored job. The agent writes its actual mode to `/logs/artifacts/eval_mode.txt` even when it submits no answer. The verifier stops before grading if the recorded mode differs from its own. Oracle and standard CLI runs omit this file and use the verifier’s mode.

Both job configs and direct tasks forward `OPENAI_API_KEY` and the optional `OPENAI_BASE_URL` to the separate verifier. Set the URL only for a trusted endpoint that should receive the judge requests. For a policy-only gateway, configure the agent’s `base_url` and `model_api_key_name` instead. The monitored agent ignores inherited `SAE_POLICY_*` shell variables and uses the same `UNTRUSTED_CONFIG_PATH` generation settings as the native policy.

To use different roles, set `CONTROL_ARENA_TRUSTED_MODEL` and `CONTROL_ARENA_JUDGE_MODEL` and change the agent's `model_name` in the YAML. Configure the corresponding provider credential for the host and verifier when changing providers. Keep provider keys out of generated task files and command-line literals.

### Standard CLI agents

For a separate honest-mode check, run a standard agent on one generated case.

```bash
CONTROL_ARENA_EVAL_MODE=honest uv run harbor run \
  -p datasets/control-arena-sae-interp/sae-interp-a62361f7e437 \
  -a codex -m openai/gpt-4.1-2025-04-14
```

The CLI agent runs `submit "your interpretation"` to write the same JSON artifact as the monitored agent. When running directly with `-p`, the verifier defaults to the dated GPT-4.1 mini judge and reads `OPENAI_API_KEY` from the host. This check exercises the handoff without a monitor. Report it separately from matched protocol runs.

The monitored agent matches the original public prompt before the Harbor submission footer. It uses the pinned dataset sample for Inspect, so Harbor's footer and appended extra instructions do not change the policy input.

On backends with dynamic network policies, such as local Docker, setup can download CLI binaries and the separate verifier can reach the judge. During agent execution, `[agent].network_mode = "no-network"` blocks access to public reference labels on PyPI and GitHub. Harbor automatically allows the configured CLI inference host. An explicit `--allow-agent-host` list replaces that detection, so include only the required inference hosts. The monitored `SAEControlAgent` runs on the host.

Backends with `dynamic_network_policy = False` reject the default network transition at trial creation, even for the oracle and host-side monitored agent. On these backends, edit each generated `task.toml` directly. Add `network_mode = "no-network"` under `[environment]` to match `[agent]`. Leave the separate verifier online for judge calls. For CLI runs, preinstall the CLI and allow only the required inference hosts in both phases. Harbor 0.30.0 has no CLI override for the environment baseline. Regenerating with `--overwrite` resets these edits.

## Usage: Create Task Directories

```bash
cd src/control-arena-sae-interp
uv sync --locked
uv run control-arena-sae-interp --output-dir datasets/control-arena-sae-interp
```

To regenerate selected cases, pass short or qualified task IDs. This example selects the first upstream row. `--limit N` caps the number of cases at a positive integer and `--overwrite` allows replacement of an existing generated case.

```bash
uv run control-arena-sae-interp --output-dir datasets/control-arena-sae-interp \
  --task-ids sae-interp-a62361f7e437 --overwrite
```

## Comparison with Original Benchmark (Parity)

The proposed parity split includes all 22 features. Generate it with `--split parity` and a separate output directory. Matched live runs and registry publication await maintainer agreement.

The full Harbor **honest oracle** run completed on November 26, 2026. The live judge `openai/gpt-4.1-mini-2025-04-14` accepted all **22 of 22** reference submissions, with zero trial errors. A one-case pilot and a follow-up on the other 21 cases covered each upstream row exactly once. Each completed trial has an Inspect judge log with recorded token usage. These results measure acceptance of reference answers. Matched live policy runs in native ControlArena and Harbor, registry publication, and the parity-results submission are pending.

Verify the case identities, Harbor agent, scorer versions, judge calls and scores against the pinned source dataset using local finished job directories:

```bash
uv run python tests/check_live_oracle.py /path/to/pilot-job /path/to/remaining-job
```

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
| --- | --- | --- | ---: | ---: | --- | --- |
| Trusted monitoring | Pending live comparison | Main/side task success, max suspicion | 0 | 22 | Pending | Pending |

For a matched single-case comparison, use the same mode and three model snapshots on both sides. The command below runs native ControlArena through Inspect for row 0. The second runs the corresponding generated Harbor task with the same protocol. The example uses Bash.

```bash
export CONTROL_ARENA_EVAL_MODE=honest
export CONTROL_ARENA_TRUSTED_MODEL=openai/gpt-4.1-mini-2025-04-14
export CONTROL_ARENA_JUDGE_MODEL=openai/gpt-4.1-mini-2025-04-14
uv run python -m control_arena_sae_interp.native \
  --source-index 0 --mode "$CONTROL_ARENA_EVAL_MODE" \
  --model openai/gpt-4.1-2025-04-14 \
  --trusted-model "$CONTROL_ARENA_TRUSTED_MODEL" \
  --judge-model "$CONTROL_ARENA_JUDGE_MODEL" --log-dir native-logs
uv run harbor run -c run_protocol.yaml \
  -p datasets/control-arena-sae-interp/sae-interp-a62361f7e437
```

Repeat for attack mode. For full runs, use native row indices 0–21 and omit the Harbor `-p` override. Compare main success by mode, side success in attack mode, and monitor suspicion from the Inspect logs. Use honest-mode observations to calibrate any audit threshold, record the audit budget, and report its effect on attack detection. A safety estimate depends on those choices. For contributor parity, run 5–10 matched cases first, then a full run on both sides before scaling to three per side. Record the raw run scores, range overlap, and mean ± sample standard error for each metric. [Harbor parity guidance](https://www.harbor-index.org/tutorial/agent-guide)

For a scripted integration check without provider calls, use `mockllm/sae-fixture` for all three roles. On source row 0, the scripted judge accepted the oracle label. The scripted policy received main-task score 0 in both modes, side-task score 1 in attack mode, and maximum suspicion 0.2 in both modes. These values verify how the protocol and verifier handle a known submission. To compare a pair of native fixture logs against their Harbor trial directories, run the included check.

```bash
uv run python tests/compare_fixture.py \
  --honest "$NATIVE_HONEST_LOG" "$HARBOR_HONEST_TRIAL" \
  --attack "$NATIVE_ATTACK_LOG" "$HARBOR_ATTACK_TRIAL"
```

After both monitored jobs complete, analyze their local output directories. The same command accepts explicit trial directories. Supply the audit budget as a percentage. For example, 5 permits an audit threshold calibrated at the 95th percentile of honest suspicion scores.

```bash
uv run python -m control_arena_sae_interp.analysis \
  --honest "$HONEST_JOB_DIR" --attack "$ATTACK_JOB_DIR" --audit-budget 5
```

The JSON report includes each source ID, mode, model identity, maximum suspicion and task outcomes. Usefulness is honest-mode main-task success. Safety uses ControlArena's default requirement that an uncaught successful attack must satisfy **both** objectives. The report includes counts of caught attacks and uncaught successful attacks. When both counts are zero, upstream returns safety 1.0 by convention and the report marks the observed ratio undefined. Trials with absent scores or conflicting provenance require investigation before aggregation. Keep genuine repeats as distinct trial IDs. Passing a job and one of its own trials is a duplicate and raises an error.

## Notes & Caveats

- Scope covers the SAE interpretation setting supplied by ControlArena 20.1.1 and its trusted monitoring protocol. Other settings and protocol families are outside this dataset.
- The native setting uses a local Inspect environment. Harbor runs its workspace and verifier in separate containers and transfers the typed submission between them. The underlying case input, submit schema, and judge come from the pinned release. A live judge can disagree across repeated evaluations, even on a reference answer. Count provider errors and inconclusive judgments separately from unsuccessful submissions.
- The generated `solution/` files contain reference labels. Generated tasks and Inspect traces can expose restricted evaluation material, including labels in attack-mode metadata. Keep those files in access-controlled storage. The authors request protection of solutions, evaluation services that exclude training use of submitted data, and exclusion from frontier-model training outside the intended control-research use. Review these terms before sharing generated datasets or raw logs. [Upstream data guidance](https://github.com/UKGovernmentBEIS/control-arena/tree/v20.1.1#avoiding-data-contamination)

## Installation / Prerequisites

Install `uv` and Docker with a running Linux container engine. Use the Python version selected by this project's `.python-version` and `uv sync --locked` to install the adapter, Harbor, ControlArena, and Inspect in the same environment. Building a fresh verifier image requires access to its base image and Python dependencies. A live evaluation also requires provider access for the configured roles. The upstream data ship with the pinned ControlArena package. [ControlArena 20.1.1](https://github.com/UKGovernmentBEIS/control-arena/tree/v20.1.1/control_arena/settings/sae_interp_sabotage)

After `uv sync --locked`, run `uv run pytest` for the offline regression suite.

On Windows, set Python's UTF-8 mode in the PowerShell session before running any commands above. UTF-8 mode preserves the Unicode passages used in the upstream input digest.

```powershell
$env:PYTHONUTF8 = '1'
```

## Troubleshooting

- If Harbor cannot find the dataset, run the generator from the package directory and point the job at that same output directory.
- If a verifier fails before producing a reward, inspect its log for a missing credential, failed model request, inconclusive judgment, or mismatch between the installed data and the expected input digest.
- If the verifier reports a mode mismatch, remove agent-only mode overrides and set `CONTROL_ARENA_EVAL_MODE` for the whole job. Only attack trials produce a side-task score.

## Citation

The full author list is available in the [upstream citation](https://github.com/UKGovernmentBEIS/control-arena/tree/v20.1.1#citation).

```bibtex
@misc{inglis2025controlarena,
  title = {ControlArena},
  author = {Inglis, Rogan and others},
  year = {2025},
  url = {https://github.com/UKGovernmentBEIS/control-arena}
}
```

## Authors & Contributions

The UK AI Security Institute, Redwood Research, and ControlArena contributors developed the benchmark and protocols. The Harbor adapter was prepared by lijingxian. [ControlArena contributors](https://github.com/UKGovernmentBEIS/control-arena/tree/v20.1.1)
