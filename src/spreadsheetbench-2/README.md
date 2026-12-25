# SpreadsheetBench 2 for Harbor

## Overview

Generate all 321 tasks from the pinned SpreadsheetBench 2 release. All 321 tasks include the original input workbook and a packaged Harbor oracle solution (297 numeric reference workbooks, 5 visualization reference workbooks, and 19 visualization Python chart solvers). [Benchmark](https://github.com/RUCKBReasoning/SpreadsheetBench-2) · [Dataset](https://huggingface.co/datasets/KAKA22/SpreadsheetBench-v2)

## What is SpreadsheetBench 2?

The benchmark tests end-to-end spreadsheet workflows. Its public archive contains 100 Debugging, 100 Financial_Model, 97 Template and 24 Visualization tasks. The first three categories use workbook comparisons. The fourth uses a visual checklist.

## Adapter Features

The agent receives the original request and a workbook at `/workspace/input.xlsx`. It saves `/workspace/output/answer.xlsx`. Visualization also accepts `answer.png`, with the upstream preference for a submitted PNG when both are present.

For numeric tasks, LibreOffice refreshes formula caches with iterative calculation enabled (100 iterations, epsilon 0.0001). Bad agent-submitted workbooks that LibreOffice starts cleanly on yet cannot open as a spreadsheet document (including non-spreadsheet ODT/DOCX files saved as `answer.xlsx`) earn `0.0`, while LibreOffice startup or UNO timeouts propagate as verifier infrastructure errors rather than false zero scores. The upstream evaluator scores modification and regression regions, including filename-specific formula and font-color checks. Harbor records its binary accuracy and writes both component scores to the verifier log. For visualization, the adapter validates submitted PNGs and OOXML drawing/chart relationships (scoring malformed, encrypted, or unsupported-compression ZIPs, broken relationship XML, and unknown XML declaration encodings as `0.0` before calling the renderer or judge), exports chart objects with LibreOffice (with a range-linked OOXML fallback for native sunbursts), and sends the resulting image or images through the upstream checklist judge, routing and repair logic. Harbor uses the upstream binary accuracy as the reward. A chart passes when its checklist score is strictly greater than 0.7. The verifier logs retain the checklist score and all item decisions. The same rule applies to the Oracle and evaluated agents. For paired evaluation against the original harness, [`harbor_parity/agent.py`](https://github.com/jweihe/SpreadsheetBench-2/blob/4a5b53d52d1965cfb0e6db784c6c3dc8481d5c69/harbor_parity/agent.py) (`PairedClaude`) runs the pinned `claude-code@2.1.322` binary inside both harnesses under identical turn, effort, and timeout flags.

## Generated Task Structure

| Path | Contents |
| --- | --- |
| `instruction.md`, `task.toml` | Original instruction, category, upstream ID and revision pins |
| `environment/` | Input workbook, LibreOffice runtime and Dockerfile |
| `tests/` | The category's original grader and private comparison data |
| `solution/` | Oracle entry point and the reference workbook, chart or solver for supported tasks |

Harbor transfers `/workspace/output/` to a fresh separate verifier container. Reference workbooks and checklists stay outside the agent image, and `tests/grade.py` rejects symlinked or non-regular submissions before evaluation.

## Run Evaluation / Harness

### Running with Datasets Registry

```bash
# Run Oracle verification on the registered Harbor dataset
harbor run --yes -d ruckbreasoning/spreadsheetbench-2 -a oracle

# Evaluate Harbor's built-in Claude Code 2.1.322 CLI agent with the 321-task parity flags (Harbor 0.28+)
harbor run --yes -d ruckbreasoning/spreadsheetbench-2 \
  -a claude-code -m anthropic/claude-sonnet-4-6 \
  --ak version=2.1.322 \
  --ak max_turns=24 \
  --ak reasoning_effort=medium \
  --ak permission_mode=dontAsk \
  --ak allowed_tools=Bash,Read,Write,Edit,Glob,Grep
```

### Using Job Configurations

```bash
uv run spreadsheetbench-2 --split numeric --limit 3 --output-dir datasets/spreadsheetbench-2
harbor run --yes -c run_spreadsheetbench-2.yaml
```

### Running Individual Trial

```bash
harbor trial start -p datasets/spreadsheetbench-2/ssb2-debugging-01-01 -a oracle
```

For visualization, make `VLM_API_KEY` available to the Harbor process (pass `--yes` on Harbor `0.26+` / `0.28.0+` to auto-confirm forwarding `[verifier.env]` variables). **Judge required to reproduce the published scores:** all published Oracle (`321/321` binary `ACC = 1.0`) and 3-round Parity (`26.06%` vs `27.00%` binary `ACC`; `79.06%` vs `81.05%` chart checklist) numbers were scored with **`VLM_MODEL=mlx-community/GLM-4.6V-Flash-4bit`** (revision `bd7b20686e8cbf22ad221a3de8399cdc5a2a7e0e`) served over an OpenAI-compatible `VLM_BASE_URL` reachable from the verifier container (with `VLM_API_KEY` set to a local placeholder). When `VLM_MODEL` and `VLM_BASE_URL` are unset, `tests/visual.py` preserves upstream SpreadsheetBench 2's unmodified cloud default (`glm-4.6v` on `open.bigmodel.cn`) for registry users holding a Zhipu API key; because absolute checklist pass rates differ across VLM judges, evaluations compared directly against the published parity table should set `VLM_MODEL=mlx-community/GLM-4.6V-Flash-4bit`. The agent container receives none of these variables. Numeric grading runs completely offline (`[verifier] network_mode = "no-network"`).

## Usage: Create Task Directories

```bash
uv run spreadsheetbench-2 --output-dir datasets/full
uv run spreadsheetbench-2 --split visual --output-dir datasets/visual
uv run spreadsheetbench-2 --task-ids ssb2-debugging-01-01 --output-dir datasets/smoke
```

Use `--data-dir` for the extracted `spreadsheetbench-v2/` directory and `--source-dir` for the evaluator Git checkout at `a7bdc2d358e052d35a94768e1f487c0d9e9c0011`. The default fetches data revision `5a2215ed4121945ab09d8723df2995602090b042` and verifies the ZIP SHA-256. Each task ID includes its category. `--overwrite` replaces an existing generated task of the same identity.

For an oracle run with separately verified visual deliverables, pass `--visual-reference-dir references`. Place one `answer.xlsx` or `answer.png` in each matching task directory, such as `references/ssb2-visualization-task-133/`. Nineteen visualization tasks package Python chart solvers (`18` drawing directly from `/workspace/input.xlsx` plus `1428419` using a verified PNG for the pinned workbook and regenerating charts for modified workbooks): Task 95 produces a portfolio bubble chart, task 96 draws the three-ring expense sunburst (`expense_breakdown.py` -> `answer.png`), task 126 creates two editable earnings charts, task 129 plots six valuation ranges, task 131 calculates and draws an EBITDA waterfall, task 132 draws four labeled forecast charts, task 133 builds a battery gauge, task 134 plots six ellipse vertices clockwise, task 1411527 adds an editable invoice-count burndown chart, task 1417365 stacks quarterly sales by year, task 1420776 plots four measurements over time, task 1422635 draws a scatter plot with thresholds, task 1423401 draws five grouped column charts, task 1426290 calculates and charts patrol durations, task 1431124 creates a Service Area forecast dashboard, task 1433875 plots monthly orders with the data table in the chart, task 1434951 plots two sales series with Year and Month axes, and task 1437004 builds a three-chart dashboard. The remaining five visualization tasks and all 297 numeric tasks package the released reference workbook (`1419935` via `oracles/volleyball.py`). The verifier grades each deliverable through the standard submission path.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- |
| Claude Code 2.1.322 | Claude Sonnet 4.6 | Binary accuracy | 3 per side | 321 | 26.06% ± 0.42 pp | 27.00% ± 0.85 pp |

**Scenario 2 parity design (`added_agents = ["None"]`):** Upstream SpreadsheetBench 2 ships SWE-agent scripts (`SWE-agent/config/spreadsheet.yaml`) and has no Harbor-compatible CLI agent, so the original benchmark was forked at [`jweihe/SpreadsheetBench-2@4a5b53d52d1965cfb0e6db784c6c3dc8481d5c69`](https://github.com/jweihe/SpreadsheetBench-2/tree/4a5b53d52d1965cfb0e6db784c6c3dc8481d5c69/harbor_parity) to run standard **`claude-code@2.1.322`** (`claude -p --model claude-sonnet-4-6 --no-session-persistence --output-format json --max-turns 24 --effort medium --permission-mode dontAsk --strict-mcp-config --setting-sources "" --tools Bash,Read,Write,Edit,Glob,Grep --allowedTools Bash Read Write Edit Glob Grep`). No custom benchmark agent is added under `src/spreadsheetbench-2/`. On `harbor==0.23.0` (which predated Harbor `0.28+`'s `ClaudeCodeOptions` for `--max-turns`, `--effort`, `--permission-mode`, `--allowedTools`, and cached standalone binary upload), `harbor_parity/agent.py` (`PairedClaude`) uploaded that exact pinned `claude-code@2.1.322` Linux CLI binary into each container without custom tools or prompt changes. On Harbor `0.28+`, Harbor's built-in `-a claude-code` exposes those CLI flags natively via `--ak` (pass `--ak permission_mode=dontAsk` to match the archived runs instead of Harbor `0.28+`'s default `bypassPermissions`; `--strict-mcp-config` and `--setting-sources ""` are CLI isolation flags used only by `PairedClaude`, and `task.toml` ships `[agent] timeout_sec = 1800` matching the 1,800-second parity timeout).

Across three independent 321-task runs per side on Harbor `0.23.0` (medium effort, 24 turns, 1,800-second rollout timeout, with Anthropic's immutable pinned first-party snapshot ID `claude-sonnet-4-6` [`canonicalModel: "claude-sonnet-4-6"`, `provider: "firstParty"`, released `2026-02-17`; Anthropic retired `-YYYYMMDD` suffixes starting with Claude 4.6]), the original harness scored `25.23%` (81/321), `26.48%` (85/321), and `26.48%` (85/321), while Harbor scored `26.48%` (85/321), `25.86%` (83/321), and `28.66%` (92/321). The observed run-score ranges overlap (`[25.23%, 26.48%]` vs `[25.86%, 28.66%]`), and the table reports `mean ± sample SEM`. For the 24 chart tasks, the 3-run mean checklist scores were `79.06% ± 0.56 pp` (`80.11%`, `78.85%`, `78.21%`) on the original harness and `81.05% ± 1.94 pp` (`78.61%`, `79.68%`, `84.88%`) on Harbor, using the same portable renderer and `mlx-community/GLM-4.6V-Flash-4bit` (`bd7b20686e8cbf22ad221a3de8399cdc5a2a7e0e`) judge. In Round 1, both sides passed 68 of the same tasks (13 original-only, 17 Harbor-only). [Paired results](parity_experiment.json) · [Pinned original-side parity fork (`4a5b53d`)](https://github.com/jweihe/SpreadsheetBench-2/tree/4a5b53d52d1965cfb0e6db784c6c3dc8481d5c69/harbor_parity)

```bash
# Clone the pinned Scenario 2 parity fork commit
git clone https://github.com/jweihe/SpreadsheetBench-2.git /tmp/ssb2-parity
git -C /tmp/ssb2-parity checkout 4a5b53d52d1965cfb0e6db784c6c3dc8481d5c69

# Harbor side — Harbor 0.28+ built-in Claude Code 2.1.322 against current allowlisted tasks (4c4413d; 1800s timeout in task.toml)
uv run spreadsheetbench-2 --output-dir datasets/spreadsheetbench-2
harbor run --yes -p datasets/spreadsheetbench-2 \
  -a claude-code -m anthropic/claude-sonnet-4-6 \
  --ak version=2.1.322 \
  --ak max_turns=24 \
  --ak reasoning_effort=medium \
  --ak permission_mode=dontAsk \
  --ak allowed_tools=Bash,Read,Write,Edit,Glob,Grep

# Harbor side — exact Harbor 0.23.0 offline standalone claude-2.1.322 binary uploader used in the archived runs.
# Targets the archived task snapshot (harbor-datasets#73 commit 5023b79760f4ec78445b981d1c2d86c2839d8543,
# network_mode="public" on harbor==0.23.0); host.docker.internal is intentionally omitted from allowed_hosts in 4c4413d.
PYTHONPATH=/tmp/ssb2-parity/harbor_parity \
  PARITY_CLAUDE_BINARY=/path/to/claude-2.1.322-linux \
  PARITY_AGENT_URL=http://host.docker.internal:19765 \
  PARITY_MAX_TURNS=24 PARITY_EFFORT=medium PARITY_MAX_BUDGET_USD=none PARITY_TIMEOUT_SECONDS=1800 \
  harbor run --yes -p datasets/spreadsheetbench-2-5023b79 \
    --agent-import-path agent:PairedClaude -m claude-sonnet-4-6

# Original side (3 independent 321-task runs via jweihe/SpreadsheetBench-2@4a5b53d)
PARITY_CLAUDE_BINARY=/path/to/claude-2.1.322-linux \
  PARITY_AGENT_URL=http://host.docker.internal:19765 \
  PARITY_MODEL=claude-sonnet-4-6 \
  PARITY_MAX_TURNS=24 PARITY_EFFORT=medium PARITY_MAX_BUDGET_USD=none PARITY_TIMEOUT_SECONDS=1800 \
  python3 /tmp/ssb2-parity/harbor_parity/run_original.py \
    --data-dir /path/to/spreadsheetbench-v2 --harbor-tasks-dir datasets/spreadsheetbench-2 \
    --manifest /tmp/ssb2-parity/harbor_parity/ssb2-full.json --output runs/original-trial1 --workers 2
python3 /tmp/ssb2-parity/harbor_parity/score_original.py \
  --data /path/to/spreadsheetbench-v2 --submissions runs/original-trial1 \
  --render-tools datasets/spreadsheetbench-2/ssb2-visualization-task-95/tests --output runs/original-trial1-scores
```

Across the three paired Harbor rounds (`963` total task-runs), `53` initial Harbor attempts aborted before verification and are recorded under `recovered_trials` (`23` in Round 1, `14` in Round 2, and `16` in Round 3). Replacement was strictly gated on the absence of `verifier/reward.txt` (`initial_verifier_ran == false` on all `53/53`, enforced in the report builder so no scored attempt could ever be replaced): `12` failed with `EnvironmentStartTimeoutError` (`6` in Round 2, `6` in Round 3) before the agent container started, and `41` (`23`, `8`, and `10` across Rounds 1–3) failed during `PairedClaude.run` on upstream HTTP API errors (`21` transient HTTP `500`/`502`/`503` gateway errors and `20` HTTP `401`/`402` quota-exhaustion interruptions). Those `41` entries carry the exception text `"Claude Code failed: success"` because `claude -p --output-format json` populates `"subtype": "success"` in its JSON envelope alongside `"is_error": true` and `"terminal_reason": "api_error"`, and `PairedClaude` formatted `f"Claude Code failed: {response.get('subtype')}"`. `52` of the `53` aborted attempts had zero files in `/workspace/output/`, and the single mid-turn HTTP `502` abort with a partial workbook (`ssb2-template-02-06` in Round 1) also scored `0.0` on its replacement. Every initial exit record is audited in [`recovered_trials_initial_exits.json`](https://github.com/jweihe/SpreadsheetBench-2/blob/4a5b53d52d1965cfb0e6db784c6c3dc8481d5c69/harbor_parity/recovered_trials_initial_exits.json).

The original evaluator also rescored the saved Harbor submissions. It reproduced Harbor's pass/fail decisions on all 26 numeric tasks for which the independent runs had different outcomes. On all 24 chart submissions, it reproduced every checklist decision, score and pass/fail result.

For numeric replay, follow the upstream cache-refresh procedure on private copies of the original and golden workbooks and on each candidate output. Use upstream task IDs for the output filenames. Compare its per-task accuracy and regression/modification components with the Harbor trial's `verifier/details.json`. For a visual replay, render the same submitted workbooks with Excel on Windows and with the generated Linux task, using the same judge model and checklist. Record chart counts, item decisions and both score metrics. [Upstream evaluation instructions](https://github.com/RUCKBReasoning/SpreadsheetBench-2/tree/a7bdc2d358e052d35a94768e1f487c0d9e9c0011/evaluation)

```bash
# The numeric command expects the refreshed Debugging split in data/Debugging/.
python evaluation/evaluation.py --model replay --dataset Debugging --outputs-dir outputs
python evaluation/run_visual_vlm_checklist_eval.py --tasks-json data/spreadsheetbench-v2/Visualization/dataset.json --output-dir visual_outputs
```

To replay one visual task on Windows with Excel, install pywin32, openai, openpyxl and Pillow and set the same judge key. Use the generated verifier directly with the submitted XLSX. Its Excel backend uses the upstream COM exporter. The Linux task defaults to `--visual-backend portable`. Use `--visual-backend libreoffice` to isolate Calc exports.

```bash
python datasets/visual/ssb2-visualization-task-95/tests/grade.py --visual-backend excel --output submission/answer.xlsx --logs excel-report
```

The Harbor oracle earned 1.0 on all 297 numeric tasks (100 Debugging, 100 Financial_Model and 97 Template). Every submitted workbook matched its released reference by SHA-256 and earned 1.0 for regression, modification and binary accuracy. The standalone Linux verifier reproduced those scores. In a Harbor Docker trial, Debugging 01_01 scored 1.0 with the oracle and 0.0 with the no-op agent.

Eight submissions spanning all three numeric categories were recalculated independently with the upstream UNO script and scored by its evaluator. All fields in the original and Harbor score records matched. Five submissions were reference workbooks (Debugging 01_01 and 05_06, Financial_Model 01_01 and 06_01, and Template 01_01). The other three were the unchanged Debugging 01_01 and Financial_Model 06_01 inputs and the Template 01_01 reference with a single incorrect value in `BondAccounting!N3`. Both graders gave the latter 0.9885 for modification accuracy, 1.0 for regression accuracy and 0 for binary accuracy.

A local paired pilot ran `claude-code@2.1.322` with `claude-sonnet-4-6` once per side on six numeric tasks. Both sides passed 2/6 tasks (33.33% binary accuracy), Template 06_05 and Template 15_04. The task set also covered Debugging 01_01, Financial_Model 01_01 and Templates 01_02 and 11_04. One Harbor command timed out and was retried under the same settings before scoring. An earlier six-task Haiku pilot produced 0% binary accuracy on both sides in all three runs. These pilots covered numeric subsets prior to the three full 321-task runs; native Excel COM chart comparisons remain pending.

To compare rendering before making model calls, collect submissions as `submissions/<task-name>/answer.xlsx`. Run a capture on each system and compare the resulting reports and PNG files.

```bash
python scripts/replay_charts.py capture --backend portable --grader-dir datasets/visual/ssb2-visualization-task-95/tests --submissions submissions --out linux
python scripts/replay_charts.py capture --backend excel --grader-dir datasets/visual/ssb2-visualization-task-95/tests --submissions submissions --out excel
python scripts/replay_charts.py compare linux/report.json excel/report.json
```

On three identical images, the upstream CLI and the generated verifier agreed on every checklist item with each of two local judges. With the 4-bit `mlx-community/GLM-4.6V-Flash-4bit` (`bd7b20686e8cbf22ad221a3de8399cdc5a2a7e0e`) model, the Task 95 bubble chart earned 27/28, a blank white image earned 0/28, and the Task 96 sunburst earned 28/29. With the 4-bit Qwen3-VL-2B-Instruct model, all three images received full credit, including the blank control. These runs use the original checklist prompt and scoring code. In a separate renderer-only baseline on the 24 **raw, unmodified** upstream Excel `.xlsx` files exported directly through headless Calc without Excel COM or packaged chart solvers (covering 813 checklist items), `GLM-4.6V-Flash-4bit` scored a mean checklist reward of `0.6860` (`15/24` above `0.7`), because 9 Excel-authored reference workbooks rely on Excel-specific rendering features (ChartEx, PivotChart slicer caches, secondary category axes, or multi-chart frame layout) that degrade under raw headless Calc export. With the adapter's **packaged Oracle deliverables** (`chartex.py` + verified chart solvers and PNG previews, matching the standard Linux submission path available to agents), **all `24/24` visualization tasks pass `> 0.7` (`17/24` at `1.0000`, `7/24` at `0.8462–0.9836`, yielding `321/321` total Oracle `reward = 1.0`, `0` exceptions)** under the same `mlx-community/GLM-4.6V-Flash-4bit` judge across Harbor `0.23.0`, `0.28.0`, and the regenerated `harbor-datasets#73@4c4413d` tasks on Harbor `0.29.0` ([`oracle-4c4413d` results (`100` Debugging, `100` Financial_Model, `97` Template, `24` Visualization)](https://github.com/jweihe/SpreadsheetBench-2/tree/be8e332c37d68cd30d99ffc05aca7ec87efa86c1/harbor_parity/oracle-4c4413d)). All published Oracle and parity scores use `VLM_MODEL=mlx-community/GLM-4.6V-Flash-4bit`; cloud `glm-4.6v` and native Windows Excel COM numbers are not reported here and should not be mixed directly with the `GLM-4.6V-Flash-4bit` table without re-scoring both sides under the same judge.

## Notes & Caveats

**Container isolation, egress allowlist, and symlink hardening:** All spreadsheet and plotting libraries (`LibreOffice Calc/Draw`, `python3-uno`, `openpyxl`, `pandas`, `numpy`, `matplotlib`, `Pillow`, `xlsxwriter`) are pre-installed in `environment/Dockerfile`. `task.toml` sets `[agent] timeout_sec = 1800` and `[agent] network_mode = "allowlist"` restricting agent egress to model-provider API endpoints (`api.anthropic.com`, `api.openai.com`, `openrouter.ai`, `*.openrouter.ai`, `generativelanguage.googleapis.com`, `api.deepseek.com`, `dashscope.aliyuncs.com`, `open.bigmodel.cn`) so agents cannot download public golden workbooks from `github.com` or `huggingface.co` (matching SpreadsheetBench 2 Verified's model-API-only egress rule; the archived `harbor==0.23.0` parity runs executed before Harbor supported per-host allowlists and used `network_mode = "public"`, with archived trajectories showing zero accesses to dataset repositories or archives). `[verifier]` runs with `environment_mode = "separate"` (`network_mode = "no-network"` on all 297 numeric tasks and `"public"` only on the 24 VLM-judged visualization tasks), and `tests/grade.py` checks `lstat` / `is_symlink()` before resolving paths so symlinked or non-regular submissions score `0.0` without following links into `/tests`.

**Invalid submission vs. infrastructure error boundaries:** Missing outputs, symlinks or non-regular files, non-ZIP files, workbooks that LibreOffice starts cleanly on yet cannot open as a Calc spreadsheet (`doc.supportsService("com.sun.star.sheet.SpreadsheetDocument")` check -> `office.py` exit code `65` on **both** numeric and visualization tasks, covering corrupt archives as well as ODT/DOCX files saved as `answer.xlsx`), and visualization workbooks with missing charts, malformed/encrypted/unsupported-compression ZIP archives, broken OOXML relationship/chart XML, or unknown XML declaration encodings all write `reward = 0.0`. LibreOffice startup failures/timeouts (`office.py` non-`65` exit) and VLM judge/network errors raise uncaught exceptions so Harbor records them as verifier infrastructure errors rather than wrong answers.

The public numeric scorer assigns zero to a comparison component with an empty denominator. Identical workbooks can therefore earn zero on some tasks.

The portable backend exported all 38 attached charts from the 24 released visualization workbooks. LibreOffice 7.4.7.2 exported 37 charts. When an agent submits an `.xlsx` workbook for Task 96, `chartex.py` reads the submitted workbook's chart relationships, linked values, category labels, title and colors to draw its native ChartEx sunburst (shading and label placement approximate the Excel rendering); Task 96's packaged default Oracle runs `oracles/expense_breakdown.py` to emit the allowed `answer.png` sunburst directly (`28/29` under `GLM-4.6V-Flash-4bit`). Unsupported layouts and incomplete chart exports fail verification. For Task 95, the reference solver reads all nine products and scales the bubble areas by market size. Its PNG passed all 28 checklist items in a Harbor oracle trial with GLM-4.6V-Flash-4bit. In fresh default Harbor tasks, the references for 1420776 and 1423401 passed all 22 and all 91 checklist items, respectively, with the same judge.

**Packaged release & known upstream numeric grading defects (42 tasks):** This adapter packages the September 2026 release archive (`spreadsheetbench-v2-09-10.zip` at [`KAKA22/SpreadsheetBench-v2@5a2215ed4121945ab09d8723df2995602090b042`](https://huggingface.co/datasets/KAKA22/SpreadsheetBench-v2/tree/5a2215ed4121945ab09d8723df2995602090b042)) paired with upstream evaluator commit [`a7bdc2d358e052d35a94768e1f487c0d9e9c0011`](https://github.com/RUCKBReasoning/SpreadsheetBench-2/tree/a7bdc2d358e052d35a94768e1f487c0d9e9c0011) (predating upstream's December 3, 2026 [SpreadsheetBench 2 Verified](https://spreadsheetbench.github.io/blog/spreadsheetbench-2-verified/) revision). In this release, **42 numeric tasks** reject agent-saved workbooks that write the reference cell edits via `openpyxl` without Excel's pre-saved formula caches under **both** the upstream evaluator and Harbor, due to circular formulas whose Calc recalculation differs from Excel's cached values or Excel What-If Data Tables:
- `debugging-02-01` through `debugging-02-09` (`9` tasks; all of `debugging-02` except `debugging-02-10`),
- `debugging-07-01` and `debugging-07-03` through `debugging-07-10` (`9` tasks; all of `debugging-07` except `debugging-07-02`),
- `debugging-09-01` and `debugging-09-03` through `debugging-09-10` (`9` tasks; all of `debugging-09` except `debugging-09-02`),
- `debugging-10-01` and `debugging-10-03` through `debugging-10-10` (`9` tasks; all of `debugging-10` except `debugging-10-02`),
- `financial-model-07-01` through `financial-model-07-05` (`5` tasks; all of `financial-model-07`), and
- `template-16-06` (`1` task).
On `financial-model-08-01` through `financial-model-08-05`, `office.py` matches upstream `evaluation/open_spreadsheet.py` by loading workbooks under `soffice --headless` without `Hidden=True` so uncached circular formulas recalculate to `30,000,000` identically across both graders. Because the archived `harbor==0.23.0` parity runs in `parity-experiments#334` were scored with the earlier `Hidden=True` loader, `parity_experiment.json` retains the exact archived trial scores (`85/321`, `83/321`, `92/321`; `27.00% ± 0.85 pp`) so every number reproduces from the archived trial logs; rescoring all 9 archived Harbor `financial-model-08` submissions with the fixed loader raises `regression_accuracy` to `1.0` on all 9 and flips exactly one trial (`trial2/ssb2-financial-model-08-04`, `0.0 -> 1.0`, shifting Round 2 from `83/321 = 25.86%` to `84/321 = 26.17%` and Harbor mean from `27.00% ± 0.85 pp` to `27.10% ± 0.78 pp`, with run ranges `[25.23%, 26.48%]` vs `[26.17%, 28.66%]` still overlapping).

**Prompt framing vs. `SWE-agent/config/spreadsheet.yaml`:** Each generated `instruction.md` combines the task's verbatim `instruction` from `dataset.json` with the harness-neutral file path contract (`Read /workspace/input.xlsx and save the completed workbook as /workspace/output/answer.xlsx.`, plus `/workspace/output/answer.png` on Visualization tasks). It intentionally omits the SWE-agent-specific wrapper prompt in [`SWE-agent/config/spreadsheet.yaml#L12-L13`](https://github.com/RUCKBReasoning/SpreadsheetBench-2/blob/a7bdc2d358e052d35a94768e1f487c0d9e9c0011/SWE-agent/config/spreadsheet.yaml#L12-L13), including its general reminder to modify only the required cells, even though numeric grading penalizes unintended edits outside target ranges via `regression_accuracy`. Both the original-side parity runner and Harbor received the byte-identical `instruction.md` text across all three 321-task paired rounds.

The Task 1422635 solver writes the editable workbook with three formula-based groups and reference lines at 7 and 12. It also produces the allowed PNG submission. The PNG earned 39/39 in a fresh Harbor oracle trial with GLM-4.6V-Flash-4bit.

The Task 131 solver reads the opening amount and the five contributions from the source workbook and computes the closing EBITDA. The default Harbor task generated the waterfall PNG and earned 24/24 under the published checklist.

The Task 133 solver builds a half-doughnut gauge using formula-linked charged, remaining, and hidden segments. The default Harbor task produced the PNG from its source workbook and earned 9/9. In the local Calc edit test, changing the source charge updated both visible segments and the helper value, while the exported chart title retained its cached percentage.

The Task 1426290 solver computes eight daily patrol averages, highlights durations above each daily average through conditional formatting, and links the summary table to an editable dual-axis chart. The default Harbor task earned 37/37 on the generated workbook.

The Task 129 solver plots all six valuation ranges in a native Excel chart, with formula-based bar widths and endpoint labels populated from the input. The high labels are stored as text for compatibility with the Calc chart exporter. The workbook earned 24/24 in two Harbor oracle trials with GLM-4.6V-Flash-4bit, including a fresh task using the packaged solver.

The Task 126 solver creates an editable combo chart and a diverging price-impact chart on the original sheet, then exports both charts into a single PNG. The Calc vector export matched all 21 floating intervals and all 21 signed columns to the workbook. The standalone workbook earned 39/61. When the packaged solver emitted both files, Harbor selected the PNG and awarded 60/61. The local visual judge marked the floating-column criterion as failed.

The Task 132 solver generates four forecast charts with 64 source-linked point labels in the permitted PNG format. Both $100m EBIT points are shown above the requested $90m axis ceiling. The four FY27E EBIT labels include their series names and leader lines. A fresh Harbor trial earned 55/56. The local judge flagged the FY27E Mgmt-Low label, which reads `$(11)m`.

The Task 1411527 solver adds an editable Count chart with a tilted date axis. Both series link directly to the source data, so editing the input values updates the chart. The workbook retains the original Dollars chart, and the solver also generates a PNG of the two plots. A fresh Harbor oracle trial awarded the PNG 24/28 and passed the upstream accuracy threshold.

The Task 1419935 reference uses the exact `Game Progression` sheet name from the instruction. Its Excel pivot tables, charts, Team slicers and conditional formatting are preserved. Calc's chart export includes an extra `N/A` slice for blank player IDs and shows player 6 at 23.08%. The saved Excel pie cache has eight slices and assigns player 6 28.125% of the identified events.

The Task 1417365 solver generates an editable stacked column chart and the allowed PNG. An audit of the Calc export matched the endpoint coordinates of all 16 segments to the workbook, including the two zero-height segments. The PNG uses wider columns and centers the `Type A` and `TypeB` legend above the plot. A fresh Harbor task generated that PNG and received 23/23 from GLM-4.6V-Flash-4bit.

The Task 1431124 solver creates a Service Area dropdown, two formula-based tables and two editable line charts with markers. The dropdown defaults to B. In Calc, switching between all seven areas updated both tables and both charts to match the released source values. The solver produces the default area's PNG preview with point labels rounded to the nearest £10,000. Harbor awarded the standalone workbook 18/35 and the packaged PNG 35/35. The PNG places the two charts in their own frames with separate titles and legends, and all 32 value labels are legible.

The Task 1433875 solver charts January through December for each year and keeps the original Total formulas. All 56 data table cells are anchored to the editable chart. The default solver also renders a preview with the data table aligned below the month ticks, within the chart frame. The preview earned 32/32 on the published checklist. Removing only the data table lowered the score to 31/32.

The Task 1434951 solver includes native Year and Month category axes and two linear trendlines. Calc 7.4 uses the primary category labels for both native axes, so the solver adds worksheet-linked month labels to the top axis as chart drawing shapes. The Calc export shows January–August above the plot and 2010–2017 below it. The packaged workbook earned 24/25. The local visual judge marked the secondary X-axis placement criterion as failed.

The Task 1437004 solver counts TRUE flags in the source tracker, writes 12 months and annual totals as spreadsheet formulas, and builds three editable charts. Its PNG preview earned 54/54 in a fresh Harbor oracle trial with the same judge.

The released visualization checklist for Task 134 has 18 entries. The last entry has an empty instruction and description. The released workbook scored 6/18. The packaged reference draws the scatter plot from its source coordinates and scored 17/18, with only the empty entry marked as failed. A separate run with that entry removed scored the identical image 14/17 with the same judge. The adapter keeps the published checklist.

Numeric workbooks above 1.5 MB request 8 GB of memory because the upstream comparison loads up to six openpyxl workbook objects.

## Installation / Prerequisites

Use Python 3.11+, Git, uv, Docker with Compose and Harbor 0.28.0 (0.26+ recommended; the archived parity and initial Oracle runs were recorded on Harbor 0.23.0 and Oracle-verified on Harbor 0.28.0; pass `--yes` on Harbor 0.26+ when forwarding `VLM_*` verifier environment variables). Run `uv sync` in this package. Generating from a cold cache requires access to GitHub and Hugging Face. The Docker image contains Calc, its UNO Python bindings and the Python evaluation dependencies.

## Troubleshooting

Read each trial's `verifier/details.json` for cell comparison failures or checklist items. Missing submissions earn zero. A visualization infrastructure failure requires checking the chart renderer, verifier network and judge credentials. Original workbooks are fetched during generation. The adapter source tree contains no dataset archive.

## Citation

```bibtex
@article{zhu2026spreadsheetbench,
  title={SpreadsheetBench 2: Evaluating Agents on End-to-End Business Spreadsheet Workflows},
  author={Zhu, Jian and Zhang, Yuzheng and Ma, Zeyao and Zhang, Bohan and others},
  journal={arXiv preprint arXiv:2606.29955},
  year={2026}
}
```

## Authors & Contributions

Jian Zhu and colleagues created SpreadsheetBench 2 and its evaluation software. Junwei He maintains the Harbor adapter.
