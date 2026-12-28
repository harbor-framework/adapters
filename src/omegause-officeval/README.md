# OmegaUse-OfficeVal for Harbor

## Overview

Generate 100 independent Harbor tasks from the published OfficeVal inputs, instructions and task-specific graders. The default language is Chinese. The English translation is selectable at generation time. The benchmark covers Word, PowerPoint, Excel and PDF deliverables. [Benchmark](https://github.com/baidu-frontier-research/OmegaUse-OfficeVal) · [Dataset](https://huggingface.co/datasets/baidu-frontier-research/OmegaUse-OfficeVal)

## What is OmegaUse-OfficeVal?

Each task provides a professional editing request and its original files. The evaluator first checks whether the required deliverable is present and usable. The public rubric assigns points and deductions to specific properties of the deliverable.

## Adapter Features

The generator pairs files and instructions from the same dataset revision, preserves filenames and copies the matching public grader into each task. It records the upstream task ID, domain and effort metadata. The agent receives only the instruction and inputs. A separate verifier receives the output directory through Harbor's artifact transfer. Its reward is the official completion rate divided by 100. The grader records the original gate, points and per-rule results in `/logs/verifier/details.json`.

The `static` split uses 94 original non-COM graders. The `layout` split covers 001, 021, 023, 024, 025 and 039. It uses LibreOffice Writer PDF export for pagination and text positions, and Writer's layout cursor to locate table boundaries for 025. The rubric and point values come from the pinned verifier.

## Generated Task Structure

| Path | Contents |
| --- | --- |
| `instruction.md`, `task.toml` | Request, delivery paths, metadata and runtime configuration |
| `environment/input/` | The task's original data, copied to `/workspace/input/` |
| `tests/` | Public upstream grader, score normalization and layout implementation where applicable |
| `solution/` | An available reference solver or supplied reference deliverables |

## Run Evaluation / Harness

### Running with Datasets Registry

```bash
# Run Oracle verification against the registered Harbor dataset
harbor run -d baidu-frontier-research/omegause-officeval -a oracle

# Evaluate Harbor's built-in Claude Code 2.1.322 agent with the 100-task parity parameters
harbor run -d baidu-frontier-research/omegause-officeval \
  -a claude-code -m anthropic/claude-sonnet-4-6 \
  --ak version=2.1.322 \
  --ak max_turns=24 \
  --ak reasoning_effort=medium \
  --ak allowed_tools=Bash,Read,Write,Edit,Glob,Grep
```

### Using Job Configurations

Generate the dataset or reference subset locally, then run Harbor with `run_omegause-officeval.yaml` (uncomment the `claude-code` block for agent runs):

```bash
uv run omegause-officeval --split oracle --output-dir datasets/omegause-officeval
harbor run -c run_omegause-officeval.yaml
```

### Running Individual Trial

```bash
harbor trial start -p datasets/omegause-officeval/officeval-033 -a oracle
```

Each task reads `/workspace/input/` and writes final documents directly to `/workspace/output/`.

## Usage: Create Task Directories

```bash
# Default build (pinned upstream 138be6858b0e52fec3c6abb944a95cd68fa3a272; 93/100 full-credit Oracle, mean 0.9930)
uv run omegause-officeval --output-dir datasets/full
uv run omegause-officeval --language en --task-ids officeval-033 --output-dir datasets/en
uv run omegause-officeval --split layout --output-dir datasets/layout
uv run omegause-officeval --reference-dir references --split oracle --output-dir datasets/references

# Optional build against merged upstream verifier fix PR #5 (837b1b775d2cf0d502c3849eb5ad1207ec4f3b37; 100/100 Oracle, mean 1.000)
git clone https://github.com/baidu-frontier-research/OmegaUse-OfficeVal.git /tmp/officeval-src
git -C /tmp/officeval-src checkout 837b1b775d2cf0d502c3849eb5ad1207ec4f3b37
uv run omegause-officeval --source-dir /tmp/officeval-src --output-dir datasets/full-corrected
```

Place reference deliverables under `references/officeval_NNN/`. The generator includes the files in the oracle directory and preserves their names. `--source-dir` accepts a Git checkout at either the default pin `138be6858b0e52fec3c6abb944a95cd68fa3a272` or the merged upstream verifier-fix revision `837b1b775d2cf0d502c3849eb5ad1207ec4f3b37` ([OmegaUse-OfficeVal#5](https://github.com/baidu-frontier-research/OmegaUse-OfficeVal/pull/5)), and records the actual checked-out SHA in `task.toml` `[metadata].source_revision`. `--data-dir` accepts an extracted Hugging Face snapshot at `c4c2a62a5911f7a4aebf3435c6dbf48458d40b9e` with `tasks/` (or `task-en/`) and `task_files/`. The default downloads the selected task data. `--limit` and `--overwrite` support small and repeated generations.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- |
| Claude Code 2.1.322 | Claude Haiku 4.5 | Mean completion rate | 3 per side | 6 static tasks | 19.07% ± 3.04 pp | 18.22% ± 2.08 pp |
| Claude Code 2.1.322 | Claude Sonnet 4.6 | Mean completion rate | 2 per side | 6 static tasks | 36.39% ± 9.72 pp | 34.97% ± 1.10 pp |
| Claude Code 2.1.322 | Claude Sonnet 4.6 | Mean completion rate (94 independent static) | 3 per side | 94 static tasks | 31.56% ± 1.51 pp | 30.77% ± 0.46 pp |
| Claude Code 2.1.322 | Claude Sonnet 4.6 | Mean completion rate (94 static + 6 same-verifier Writer layout) | 3 per side | 100 tasks | 31.04% ± 1.45 pp | 30.81% ± 0.45 pp |

**Six-task static pilots (`026`, `033`, `067`, `070`, `085`, `090`):** Tasks `026`, `033` (Word), `067`, `070` (PowerPoint), and `085`, `090` (Excel) were chosen prior to full runs as a deterministic six-task static stratified sample covering all three primary Office formats (2 tasks per format) without Windows COM dependencies. Both pilots ran on Harbor `0.23.0` at **low effort (`PARITY_EFFORT=low`), 12 turns (`PARITY_MAX_TURNS=12`), a 540-second timeout (`PARITY_TIMEOUT_SECONDS=540`), and a `$0.40` per-rollout budget cap (`PARITY_MAX_BUDGET_USD=0.40`)**. Their uncertainty is the sample standard error across runs, and run-score ranges overlap on both models. Regrading the first six Harbor submissions from each model with the original scorer reproduced all twelve scores; the Haiku replay also matched every delivery gate and rubric decision. [Per-run results and model identifiers](parity_experiment.json)

**Full 100-task Sonnet runs (and 94-task independent static parity):** All three full 100-task Sonnet runs were executed on Harbor `0.23.0` using independent rollouts at **medium effort (`PARITY_EFFORT=medium`), 24 turns (`PARITY_MAX_TURNS=24`), a 1,800-second limit per task (`PARITY_TIMEOUT_SECONDS=1800`, matching `[agent] timeout_sec = 1800` in `task.toml`), and no per-rollout USD cap (`PARITY_MAX_BUDGET_USD=none`)**, with Anthropic's immutable pinned first-party snapshot ID `claude-sonnet-4-6` (`canonicalModel: "claude-sonnet-4-6"`, `provider: "firstParty"`, released `2026-02-17`; Anthropic retired `-YYYYMMDD` suffixes starting with Claude 4.6).
- **Independent static parity (`94` tasks):** The original side used upstream's unmodified `138be68` batch worker while Harbor used its separate verifier container. Across the 94 static tasks, the original runs scored `33.53%`, `28.58%`, and `32.57%` (**`31.56% ± 1.51 pp`**) and the Harbor runs scored `30.67%`, `30.03%`, and `31.62%` (**`30.77% ± 0.46 pp`**), with overlapping run-score ranges (`[28.58%, 33.53%]` vs `[30.03%, 31.62%]`).
- **Same-verifier Linux Writer layout replay (`6` tasks: `001`, `021`, `023`, `024`, `025`, `039`):** Because upstream's native layout backend requires Microsoft Word COM on Windows (unmeasured here), `score_original.py` invokes `tests/grade.py --backend linux` (LibreOffice Writer layout backend, including Writer table-boundary spans on `025` in place of upstream's Linux `_estimate_spans` heuristic) on both sides (`22.86% ± 0.91 pp` original vs `31.45% ± 1.60 pp` Harbor). These six tasks represent **same-verifier Writer replay** (measuring harness equivalence under the Linux Writer backend) rather than independent verifier parity against Windows Word COM. Across all 100 tasks combined, the original runs scored `32.99%`, `28.21%`, and `31.91%` (**`31.04% ± 1.45 pp`**) vs Harbor's `30.52%`, `30.22%`, and `31.69%` (**`30.81% ± 0.45 pp`**).

Reproduce both sides of the 100-task parity experiment using the pinned [original-side parity fork (`b9ce010d671f6d9342a44741ffbcd97b2e815c7e`)](https://github.com/jweihe/OmegaUse-OfficeVal/tree/b9ce010d671f6d9342a44741ffbcd97b2e815c7e/harbor_parity), the [published parity and Oracle artifacts](https://huggingface.co/datasets/jwhe/omegause-officeval-parity-experiments/tree/f4252c0524c1071fa3c8f6981fda1b7ad28b4f79/adapters/omegause-officeval) ([parity-experiments#329](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/329)), and the [registered Harbor dataset](https://huggingface.co/datasets/harborframework/harbor-datasets/discussions/72):

```bash
# Clone the pinned parity harness commit
git clone https://github.com/jweihe/OmegaUse-OfficeVal.git /tmp/officeval-parity
git -C /tmp/officeval-parity checkout b9ce010d671f6d9342a44741ffbcd97b2e815c7e

# Harbor side (exact Harbor 0.23.0 PairedClaude binary invocation used in the archived runs)
uv run omegause-officeval --output-dir datasets/omegause-officeval
PYTHONPATH=/tmp/officeval-parity/harbor_parity \
  PARITY_CLAUDE_BINARY=/path/to/claude-2.1.322-linux \
  PARITY_AGENT_URL=https://api.anthropic.com \
  PARITY_EFFORT=medium PARITY_MAX_TURNS=24 PARITY_TIMEOUT_SECONDS=1800 PARITY_MAX_BUDGET_USD=none \
  harbor run -p datasets/omegause-officeval \
    --agent-import-path agent:PairedClaude -m claude-sonnet-4-6

# Harbor side (equivalent built-in Claude Code CLI invocation on Harbor 0.28+)
harbor run -p datasets/omegause-officeval \
  -a claude-code -m anthropic/claude-sonnet-4-6 \
  --ak version=2.1.322 --ak max_turns=24 --ak reasoning_effort=medium \
  --ak allowed_tools=Bash,Read,Write,Edit,Glob,Grep

# Original side (3 independent 100-task runs via jweihe/OmegaUse-OfficeVal@b9ce010;
# for the 6-task pilots, set PARITY_EFFORT=low PARITY_MAX_TURNS=12 PARITY_TIMEOUT_SECONDS=540 PARITY_MAX_BUDGET_USD=0.40)
PARITY_CLAUDE_BINARY=/path/to/claude-2.1.322-linux \
  PARITY_AGENT_URL=https://api.anthropic.com \
  PARITY_MODEL=claude-sonnet-4-6 \
  PARITY_EFFORT=medium PARITY_MAX_TURNS=24 PARITY_TIMEOUT_SECONDS=1800 PARITY_MAX_BUDGET_USD=none \
  python3 /tmp/officeval-parity/harbor_parity/run_original.py \
    --data-dir /path/to/officeval-data --harbor-tasks-dir datasets/omegause-officeval \
    --manifest /tmp/officeval-parity/harbor_parity/officeval-full.json --output runs/original-trial1 --workers 4
python3 /tmp/officeval-parity/harbor_parity/score_original.py \
  --submissions runs/original-trial1 --harbor-tasks-dir datasets/omegause-officeval --output runs/original-trial1-scores
```

In the first full run, the static means were 33.53% and 30.67% on the original side and Harbor, respectively. The layout means were 24.61% and 28.27%. Two Harbor documents with independently verified format errors counted as failed deliveries. Across the other 98 pairs, the means were 32.92% and 31.15%.

Replaying all 100 archived Harbor submissions with the original evaluator reproduced all rewards and delivery-gate decisions. The two malformed submissions and one output directory containing a forbidden script failed delivery checks. The replay also reproduced every rule score for the remaining 97 submissions.

To compare the six layout tasks, give both machines the same generated tasks and a directory containing `officeval-NNN/` folders of submitted documents. Install the upstream verifier dependencies on both machines, including pywin32 and Microsoft Word on Windows. Run the Linux command where Writer, its UNO Python bindings and CJK fonts are installed. Compare the reports on either machine.

```bash
python scripts/replay.py capture --backend linux --tasks datasets/full --submissions submissions --report linux.json
python scripts/replay.py capture --backend native --tasks datasets/full --submissions submissions --report windows.json
python scripts/replay.py compare windows.json linux.json
```

The comparison checks hashes of the original inputs and submissions, source revisions, the delivery gate, normalized scores and individual rule deltas. In a Harbor Docker smoke run, 033 scored 1.0 with the reference solver and 0.0 with the no-op agent. On Debian, all 100 verifiers returned a result when given the editable inputs as attempted submissions. The delivery gate admitted 77 submissions, including all six layout controls, and rejected 23. For the 94 static tasks, the original batch CLI and generated verifiers agreed on every delivery gate and score for identical submissions. They produced identical rule text, point limits, earned points and hit decisions for all 2,690 rubric entries reached. A second replay on six completed reference submissions (033, 067, 085, 090, 097 and 099) also matched in every field.

Replay a static comparison using the ZIP submitted to the upstream CLI and its completed job directory. The script checks the ZIP digest against the job and returns a nonzero exit code for mismatches.

```bash
python scripts/compare_static.py --tasks datasets/full --package submissions.zip --upstream-results results/JOB_ID --report static-comparison.json
```

## Notes & Caveats

- **Container isolation, egress allowlist, and output sanitization:** All required Office/PDF/image libraries (`LibreOffice`, `python-docx`, `python-pptx`, `openpyxl`, `XlsxWriter`, `pdfplumber`, `pypdfium2`, `pypdf`, `Pillow`, `opencv-python-headless`, `reportlab`, `pyopenvba`) are pre-installed in `environment/Dockerfile`. `task.toml` sets `[agent] timeout_sec = 1800` and `[agent] network_mode = "allowlist"` restricting agent egress to model-provider API endpoints (`api.anthropic.com`, `api.openai.com`, `openrouter.ai`, `*.openrouter.ai`, `generativelanguage.googleapis.com`, `api.deepseek.com`, `dashscope.aliyuncs.com`) so agents cannot fetch public ground-truth verifiers or rubrics from `github.com` or `huggingface.co` (the archived `harbor==0.23.0` parity runs executed before Harbor added per-host allowlists and used `network_mode = "public"`, with archived trajectories showing zero accesses to upstream repositories or Hugging Face). `[verifier]` runs with `environment_mode = "separate"` and `network_mode = "no-network"`; `tests/grade.py` rejects symlinks, special files, and unexpected subdirectories (`UNEXPECTED_SUBDIR`) at the delivery gate and copies only top-level regular deliverable files into a sanitized temporary sibling directory before invoking the task verifier, preventing agent-planted subdirectories (such as `output/input/` or `output/输入文件/`) from spoofing `_find_baseline` lookups.
- **Appended workspace path note & verifier infrastructure exceptions:** `adapter.py` appends a single sentence to each task instruction (`输入文件在 /workspace/input/。请把最终交付文件直接保存到 /workspace/output/。` in Chinese; `Read the files in /workspace/input/. Save final deliverables directly in /workspace/output/.` in English) — applied symmetrically on both sides in parity — so agents target Harbor's container paths. In `tests/test.sh` and `tests/grade.py`, any pre-existing `reward.txt` is unlinked first and internal verifier or renderer exceptions (`result["status"] != "ok"`) raise an uncaught `RuntimeError` without writing `reward.txt`, so Harbor treats them as verifier infrastructure errors (`reward_valid = false`) rather than scoring `0.0`.

The public snapshot provides instructions and inputs for 100 tasks. The packaged solvers generate reference deliveries from the published benchmark materials. Task 027 reflows the released scan and adds a searchable layer using the included transcription and open font subsets. The Linux verifier awarded the following scores.

| Task | Reference deliverable | Earned / available |
| --- | --- | --- |
| 001 | Eight lesson plans, each rendered as a two-page handout | 230/230 |
| 002 | Section-specific header borders beginning at the abstract | 13/13 |
| 003 | Meeting minutes on individually ruled lines | 23/23 |
| 004 | Internship report and appraisal form with their original text preserved | 59/59 |
| 005 | Formatted undergraduate report with a separate cover and page numbering from the first body page | 42/42 |
| 006 | All 21 exam questions and solutions in the Word template with editable equations and the two original diagrams | 60/60 |
| 007 | Three-level contents with 45 page references from the rendered thesis | 56/56 |
| 008 | Chinese translation retaining all 11 figures, six editable tables, eight equations and 40 references | 127/127 |
| 009 | Repeated table headers and ten continuation markers, with each fragment kept together on its page | 46/46 |
| 010 | Editable technical route diagram with the fourth row removed and its incoming and outgoing links reconnected | 72/72 |
| 011 | Rejoined course-planning table | 5/5 |
| 012 | Reformatted community research report with an updateable contents table and separate abstract and body numbering | 49/49 |
| 013 | Reformatted energy analysis thesis with three heading levels, linked contents and numbered chapter pages | 57/57 |
| 014 | Reformatted graduate manuscript with bilingual cover, three-line tables and bookmark-linked contents | 55/55 |
| 015 | Two-page A3 answer sheet with editable answer blocks, candidate fields and composition grids | 96/96 |
| 016 | Financial management thesis with the supplied cover style, declaration and linked contents | 96/96 |
| 017 | Geography workbook with a styled table of contents and updated page numbers | 65/65 |
| 018 | Reading-room operations report with numbered figure and table captions and consistent body and heading styles | 52/52 |
| 019 | Chemistry examination with a vertical cover title, four entry fields and numbered examination pages | 51/51 |
| 020 | Formatted classical Chinese lesson plan with section headings and numbered teaching activities | 54/54 |
| 021 | Reformatted project report with the original cover values retained and both technical-route diagrams removed | 69/69 |
| 022 | Retail investigation reports with the supplied cover, a linked table of contents and the revised project title | 58/58 |
| 023 | Thesis with live contents and caption indexes, Roman front folios, and the 64-row table across three pages | 63/63 |
| 024 | Reformatted thesis with figures, tables and citation links | 24/24 |
| 025 | Reformatted project plan with an intact two-page resources table and a three-page monthly ledger | 63/63 |
| 026 | Nine editable statistical tables with all 234 source data fields, using the supplied example's borders and grouped headers | 116/116 |
| 027 | Twelve deskewed A4 scan pages with a searchable text layer aligned to the questions, tables, and chart labels | 22/22 |
| 028 | Restored table borders, headings and alignment on the review form | 49/49 |
| 029 | Editable one-page training record with a shared table grid and vertically stacked comment labels | 42/42 |
| 030 | Formatted thesis with linked contents and page numbering that starts after the contents page | 69/69 |
| 031 | Nine editable exam sections in the supplied Word template, with a second composition grid | 81/81 |
| 032 | One-page application PDF with two volunteer entries, a training certificate and the original vector artwork | 34/34 |
| 033 | Updated price workbook | 67/67 |
| 034 | Bilingual contract preserving 16 paired clauses, continuous page numbers and a separate signature page | 43/43 |
| 035 | Chinese article translation in the supplied Word template with seven figures, five tables and 15 original references | 95/95 |
| 036 | 48 statement records in the original Word template with identical row heights and complete values | 41/41 |
| 037 | Editable English examination with restored reading order, four-column cloze choices and live page fields | 100/100 |
| 038 | Editable exam with the answers taken from the source PDF | 78/78 |
| 039 | Two-page service contract | 43/43 |
| 040 | Formatted introduction with the department name updated, a hanging initial, and the original image as a washed-out watermark | 72/72 |
| 041 | Updated 23-slide presentation following the speaker notes, including the contents, table, video and animations | 78/78 |
| 043 | Two editable business card faces with separately cropped source QR codes and editable vector artwork | 115/115 |
| 046 | Two editable framework diagrams with vector pressure-vessel parts and source-traced risk curves | 128/128 |
| 047 | Editable state diagram on slide 19, revised section typography and an expanded contents page | 60/60 |
| 048 | Eight case-study entrances following one click, with an embedded sound on the last case | 59/59 |
| 049 | Editable tunnel monitoring diagram with survey geometry traced from the supplied image and 30 labeled sensors | 98/98 |
| 050 | Editable systems diagram and milestone timeline with native pictograms and traced curves | 127/127 |
| 051 | Editable anomaly-detection diagram with native flow connectors and source-traced input series | 82/82 |
| 052 | Editable orange reading model with four information cards and a centered three-part framework | 119/119 |
| 053 | Editable electrochemical system diagram with the source control arrows and two laptop plots | 86/86 |
| 054 | Editable water treatment flowchart with ten stages and nine vector icons traced from the supplied image | 97/97 |
| 055 | Editable five-stage outage timeline with updated check and finish text | 90/90 |
| 056 | Editable complaint-handling flowchart with native connectors, symbols, and decision badges | 92/92 |
| 057 | Editable reaction drawing retaining the source structures and replacing the two marked bonds with single lines | 60/60 |
| 058 | Twelve editable topic labels on the contents slide | 45/45 |
| 060 | Full-width fourth slide with a newly rendered preview | 22/22 |
| 061 | Cover with the original brand images and a five-card teacher carousel with native Morph transitions | 72/72 |
| 062 | Fourteen editable slide headers and a closing slide with both supplied videos embedded | 67/67 |
| 063 | Operations review with a corrected staffing card and a two-axis monthly chart | 46/46 |
| 064 | Twelve source photos arranged across four cards, in the original sequence, with bordered slide titles | 35/35 |
| 066 | Editable seven-series trend chart and nine-year table on two new slides | 65/65 |
| 067 | Presentation with slide transitions | 38/38 |
| 068 | Merged 25-slide deck with editable PDF content, the three requested removals and consistent light blue styling | 50/50 |
| 069 | Warehouse governance diagram with box and text styles matched to the examples | 53/53 |
| 070 | Six aligned section panels on the original slide | 21/21 |
| 071 | Blue cover WordArt and two bird-protection panels using the original text and photos | 44/44 |
| 072 | Twelve slides with the original graphics and editable Chinese text reconstructed from the source artwork | 86/86 |
| 073 | Two editable flow diagrams with their original text, Song type and narrowed labels | 27/27 |
| 074 | English translation of all 46 slides of the agricultural drone plan with the original images and layout | 40/40 |
| 075 | Restyled 39-slide respiratory care deck using the supplied template colors, with the original content and imagery retained | 103/103 |
| 076 | 30-slide sales plan with the supplied text, animated body slides, and original template artwork on the closing slide | 72/72 |
| 078 | Slide button linking to the accompanying workbook | 21/21 |
| 079 | Mongolian translation of all 13 slides, retaining shape coordinates and the original graphics | 65/65 |
| 080 | Revised comic-writing lesson with the supplied illustrations, eight entrance effects and 18 distinct transitions | 104/104 |
| 081 | Three-column number entry with an editable worksheet event that moves the cursor in a serpentine order | 14/14 |
| 082 | 126 form checkboxes with linked cells and a summary of the selected items | 40/40 |
| 083 | Editable 3-D column chart linked to shipment volumes | 72/72 |
| 085 | Three S11 scatter charts | 48/48 |
| 086 | Editable pie-of-pie chart of product grades | 42/42 |
| 087 | Illustrated literacy exercises in the original tiered worksheet template | 73/73 |
| 088 | Five source product photo crops and a one-page comparison of the three highest-priced washers | 62/62 |
| 089 | Five editable financial charts with a combined growth-rate comparison | 26/26 |
| 090 | Multi-sheet summary | 56/56 |
| 091 | Converted the released receipt weight to tonnes and added a source-linked summary for 57 customers across six categories | 23/23 |
| 092 | Editable cost schedules transcribed from the image, with recalculated subtotals and printable tables | 100/100 |
| 093 | Two editable pentagons beside the value in cell C32 | 33/33 |
| 094 | Two editable charts showing the six inquiry categories and four attainment levels | 50/50 |
| 095 | Editable survey doughnut with the question centered in the ring | 70/70 |
| 096 | Editable height-entry table with a linked scatter chart | 49/49 |
| 097 | Sixteen questionnaire charts | 62/62 |
| 098 | Importance and satisfaction quadrant chart with twenty labeled survey dimensions | 45/45 |
| 099 | Survey charts | 73/73 |
| 100 | Editable chart with five adjacent registration and verification pairs, live source ranges, and registration totals | 45/45 |

For 048, the input includes no sound file. The solver synthesizes a 1.2-second effect and embeds it in the last entrance. LibreOffice imported one click trigger and eight starts spaced 0.3 seconds apart. Sound playback in PowerPoint has not been tested.

For 045, the reference solution embeds all three released videos byte for byte, in the requested order. The published verifier checks different hashes and file sizes, yielding 104/110. The same presentation earned 110/110 in an isolated verifier using the released hashes and sizes. Swapping two clips reduced this to 109/110.

For 064, the released presentation has empty core properties. The reference solver uses the document title recorded in the public rubric. It placed all twelve original photographs in order and earned 35/35.

For 065, a separate reference adds two editable wheels and a shared animation trigger to slide 10. The pinned verifier awarded 62/63. The released deck's empty core-properties part was preserved byte for byte and triggered the one-point metadata deduction. Interactive start and pause in PowerPoint remain unverified.

For 067, the released presentation has an empty core-properties part. The reference solver restores the title, subject, creator and last editor recorded in the pinned upstream rubric. The Harbor oracle earned 38/38. Use `--split oracle` to generate tasks with reference deliveries.

Task 025 uses three pages for the monthly ledger, as specified by the released document and grading rubric. The task instruction explicitly names only the tourism table as an exception to single-page tables. The rendered tourism table occupies two pages, and each other ordinary table occupies one page.

For 041, the trial-run table keeps cells D2 and D4 blank, as required by the published rubric. The released comparison workbook supplies values in those two cells.

The Task 042 reference contains the released WAV and preserves the source core-properties part byte for byte. The published verifier requires two author fields omitted from that source, resulting in 41/44. An isolated verifier requiring the core-properties part awarded 44/44 on the same submission. Removing the application summary reduced the result to 41/44.

Task 059 embeds the released 18-slide presentation with its original name. The OLE package was independently extracted and matched the released bytes. The pinned verifier scored 27/30 against a different checksum and length. The same document scored 30/30 with the released baseline, and changing the embedded ZIP comment reduced that result to 27/30. Windows click-through remains unverified.

The 008 reference was rendered with LibreOffice Math to verify that all eight editable equations appear. The 079 layout was verified with DejaVu fonts available for Mongolian Cyrillic fallback. The deck retains the template’s declared font and all 13 slides’ shape coordinates.

For 044, embedding the supplied MP4 byte for byte earned 61/66. The published verifier checks a different MD5 for that clip. Substituting the released file’s MD5 in an isolated verifier awarded 66/66, and replacing the clip with a different video reduced the score to 61/66. **Registered dataset Oracle status ([harborframework/harbor-datasets#72](https://huggingface.co/datasets/harborframework/harbor-datasets/discussions/72)):** the registered dataset uses the default published `138be6858b0e52fec3c6abb944a95cd68fa3a272` verifier build (matching the published rubrics used in all three 100-task parity runs) and earns **93/100 full-credit tasks (`mean reward = 0.9930`, `0` exceptions)** in Harbor Oracle on both Harbor `0.23.0` and Harbor `0.28.0`. The remaining 7 tasks have known upstream `138be68` source-to-verifier discrepancies: **042** (41/44), **044** (61/66), **045** (104/110), **059** (27/30), **065** (62/63), **077** (45/70), and **084** (34/35). All seven discrepancies were reported upstream in [baidu-frontier-research/OmegaUse-OfficeVal#4](https://github.com/baidu-frontier-research/OmegaUse-OfficeVal/issues/4) and have since been merged upstream in [baidu-frontier-research/OmegaUse-OfficeVal#5](https://github.com/baidu-frontier-research/OmegaUse-OfficeVal/pull/5) ([`837b1b7`](https://github.com/baidu-frontier-research/OmegaUse-OfficeVal/commit/837b1b775d2cf0d502c3849eb5ad1207ec4f3b37), matching patch [`f7ed000`](https://github.com/jweihe/OmegaUse-OfficeVal/commit/f7ed00070888e5e47a8300de08cbd504ec037737)); generating against `837b1b7` (or `138be68` + `f7ed000`) via `--source-dir` awards **100/100 (`mean reward = 1.000`, `0` exceptions)** on both Harbor `0.23.0` and Harbor `0.28.0`, with the other 93 generated task directories matching byte for byte.

Task 077 requests four quotation cards and 15 clicks. The published verifier expects six cards and 19 clicks. The supplied four-card reference scored 45/70 with the published verifier and 70/70 with an isolated correction. The isolated verifier scored a six-card control 45/70. Playback in Microsoft PowerPoint remains unverified.

Task 084 preserves the released cheque-sheet column U width of 4.375. The pinned verifier expects 8.975 and awarded 34/35. An isolated verifier using the released width awarded the same workbook 35/35. Changing only the delivered column width to 8.975 returned the score to 34/35 in that verifier. Opening Excel’s print preview from the button remains unverified.

For 081, the source-built workbook earned 14/14 from the published static verifier. In a separate keyboard test with imported VBA enabled, LibreOffice Calc 7.4.7.2 moved the selection in both directions, crossed both row boundaries, and stayed in bounds on the last row. The handler skipped text, formulas and edits outside columns A–C. Microsoft Excel execution remains unverified.

Task 086 asks for an expense breakdown. The released workbook contains product grades and quantities, and the upstream verifier deducts points for introducing the expense labels. The reference uses the workbook's grades and quantities for the editable pie-of-pie chart on Sheet2. Its 42/42 measures agreement with that workbook and verifier.

An independent run exported the same documents with ONLYOFFICE DocumentServer Community Edition 10.0.0-169. Across six unchanged-input controls and the two completed layout solutions, five of eight normalized scores matched Writer. Four matched on every reached rule. The 024 thesis scored 19/24 on ONLYOFFICE because the spacing around figures changed. The 039 contract occupied three pages and scored 21/43. Registering the Writer image’s Noto CJK and Liberation fonts in ONLYOFFICE produced the same scores for both completed documents. Microsoft Word has yet to be measured. The six layout tasks carry the `libreoffice-layout` backend label so their results can be evaluated separately.

## Installation / Prerequisites

Use Python 3.11+, Git, uv, Docker with Compose and Harbor 0.28.0 (0.26+ recommended; the archived parity and initial Oracle runs were recorded on Harbor 0.23.0 and Oracle-verified identically on Harbor 0.28.0). Run `uv sync` in this package. Keep the generator in its own uv environment because upstream also ships a CLI named `omegause-officeval`. Container builds install LibreOffice and the Python verifier dependencies. The generated tests include upstream's Apache license and notice.

## Troubleshooting

A missing deliverable yields zero. Inspect `details.json` for gate and rubric failures. A renderer or verifier exception fails the trial. Use the same dataset revision and filenames for reference imports and paired replay.

## Citation

```bibtex
@misc{omegauseofficeval2026,
  title = {OmegaUse-OfficeVal},
  author = {{OmegaUse-OfficeVal Contributors}},
  year = {2026},
  url = {https://arxiv.org/abs/2607.27155}
}
```

## Authors & Contributions

The OmegaUse-OfficeVal contributors created the benchmark and verifiers. Junwei He maintains the Harbor adapter.
