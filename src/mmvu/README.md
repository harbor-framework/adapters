# MMVU adapter

## Overview

This adapter converts the public [MMVU validation split](https://github.com/yale-nlp/MMVU/tree/4d54223d912f498707c105ab645a921abce6e39a)
into 1,000 Harbor tasks across [583 videos](https://huggingface.co/datasets/yale-nlp/MMVU/tree/b937f414a87e9012acba49d95669020b24fa9ee9).
It covers 625 multiple-choice and 375 open-ended questions. The hidden test
split is excluded.

## What is MMVU?

[MMVU](https://arxiv.org/abs/2501.12380) tests video understanding across
27 subjects in science, healthcare, engineering and the humanities.
A model answers each question from sampled frames. The original GPT-4o judge compares its
response with the reference answer. The metric is accuracy.

## Adapter Features

- The image build checks the video hash and samples 32 JPEGs by default.
  Only the frames reach the agent image.
- The agent receives the question, reads frames from `/workspace/frames/` and
  writes its answer to `/workspace/response.txt`.
- A separate verifier uses the upstream GPT-4o prompts and schema
  with `gpt-5.4-mini-2026-03-17` by default (temperature 1.0, top_p 1.0,
  max_completion_tokens 128). This proposed replacement is pending live validation.
  Generation is free of inference calls. Running the verifier can incur charges.
  Use `--judge mock` explicitly for offline checks only.

`reward.json` records binary correctness (`reward`), mock mode
(`judge_is_mock`) and missing or unusable responses (`no_submission`).

## Generated Task Structure

```
mmvu/
├── manifest.json
└── validation-0/
    ├── task.toml
    ├── instruction.md
    ├── environment/    # Dockerfile, video metadata and frame extraction
    ├── solution/       # solve.sh and reference response
    └── tests/          # verifier, question record and upstream judge code
```

## Run Evaluation / Harness

From the adapters repository root, generate two tasks and run the oracle
with the offline mock. No API key is needed.

```bash
(cd src/mmvu && uv run mmvu --judge mock --output-dir ../../datasets/mmvu --limit 2)
harbor run -c src/mmvu/run_mmvu.yaml
```

Use a fresh `datasets/mmvu` directory. The configuration runs every task in it.

For a paid oracle run, supply a separate verifier key.

```bash
export MMVU_JUDGE_API_KEY="<your OpenAI key>"
(cd src/mmvu && uv run mmvu --judge openai --output-dir ../../datasets/mmvu-real)
harbor run -p datasets/mmvu-real -a oracle
```

## Usage: Create Task Directories

From the repository root, generate all 1,000 tasks for the real judge.
For offline validation only, append `--judge mock` to the generation command.

```bash
(cd src/mmvu && uv run mmvu --output-dir ../../datasets/mmvu)
```

Use `--overwrite` to regenerate tasks or choose a new `--output-dir` when changing options.

| Option | Purpose |
|--------|---------|
| `--split parity` | Fixed sample of 100 before other filters |
| `--source-dir` | Use a clean checkout of the pinned upstream commit |
| `--task-ids`, `--question-type`, `--limit` | Select a subset, e.g. `--task-ids validation-0` |
| `--media remote` | Download each video during the image build (default) |
| `--media local --video-dir DIR` | Copy cached videos into private task directories |
| `--frames`, `--prompt` | Set frame count and prompt style (defaults to 32 and `cot`) |
| `--allowed-host` | Replace the default agent allowlist, repeating once per host |
| `--judge-model`, `--judge-base-url` | Configure the OpenAI-compatible judge |

## Comparison with Original Benchmark (Parity)

Model parity is pending. Oracle runs below use reference answers.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|-------|-------|--------|----------------|--------------|----------------------|--------------------|
| not run | not run | Accuracy (%) | 0 | 0 of 1,000 | not run | not run |

### Validation

Harbor 0.31.0 and Docker on `linux/arm64`. Full runs used local videos.

| Check | Result |
|-------|--------|
| Historical oracle with the GPT-4o judge | 1,000/1,000 scored 1.0, no exceptions |
| Mock oracle | 1,000/1,000 scored 1.0 |
| No-op | 1,000/1,000 scored 0 |
| Mock oracle with remote downloads | 20/20 passed |
| Sampled JPEGs | Byte-identical to upstream for all 583 videos on macOS and Linux |
| Offline comparison | Both prompt variants and all 1,000 judge prompts matched. One recorded request matched the adapted upstream wrapper |

Set `MMVU_ROOT` to the absolute path of the pinned checkout and `VIDEO_DIR`
to the local video cache. Generate the full mock split before offline validation.

```bash
(cd src/mmvu && uv run --group upstream python scripts/compare_upstream.py \
  --source-dir "$MMVU_ROOT" --video-dir "$VIDEO_DIR" --output compare.json)
python3 src/mmvu/scripts/run_validation.py --dataset datasets/mmvu \
  --jobs-dir jobs --report validation.json --keep-images
```

### Proposed parity runs

Upstream submits all frames in one request. Harbor exposes them as files.
Confirm the agent, judge and empty-response rule with maintainers first.
Use the same questions, model snapshot, 32 frames, chain-of-thought prompt,
temperature 1.0 and 1,024-token response limit on both sides.

The proposed split uses seed 204 and proportional allocation by question type
and subject (largest remainders). It has 63 multiple-choice and 37 open-ended
items. Pilot 5–10 paired tasks first, then one paired run, then three total.
Budget up to 600 video requests and 600 judge calls for the three paired runs
before retries. Price video inputs from pilot usage. Budget the separate
standard Codex or Claude Code row independently from the single-request agent.
The latter must send the ordered frames followed by only the upstream prompt.

Use absolute paths. Keep all files outside the clean upstream checkout.
Set the OpenAI SDK credentials for generation separately from
`MMVU_JUDGE_API_KEY`. Set `AGENT`, `MODEL` and `HARBOR_MODEL` to the agreed
agent, video model and its Harbor ID. Check the video endpoint accepts
`max_tokens=1024` and the judge accepts `max_completion_tokens=128` first.
Run the following as a standalone Bash script from the adapters root with
`ROUND` set to 1, 2 and 3 in turn. Keep the same round number when resuming.

```bash
set -euo pipefail
: "${ROUND:?set ROUND}" "${MODEL:?}" "${AGENT:?}" "${HARBOR_MODEL:?}" "${MMVU_JUDGE_API_KEY:?}"
DATA="$PWD/datasets/mmvu-parity"
OUT="$PWD/mmvu-runs/$ROUND"
(
  cd src/mmvu
  uv run mmvu --source-dir "$MMVU_ROOT" --split parity --output-dir "$DATA"
  uv run --group upstream python scripts/generate_upstream.py \
    --source-dir "$MMVU_ROOT" --dataset "$DATA" --video-dir "$VIDEO_DIR" \
    --model "$MODEL" --output "$OUT/predictions/answers.json" --round "$ROUND" --resume
  uv run --group upstream python scripts/evaluate_upstream.py --source-dir "$MMVU_ROOT" \
    --output_dir "$OUT/predictions" --eval_dir "$OUT/scored" --round "$ROUND" --resume
)
harbor run -p "$DATA" -a "$AGENT" -m "$HARBOR_MODEL" --job-name "parity-$ROUND"
```

Both scripts keep private per-ID attempt histories beside their outputs in
hidden `.NAME.json.state` directories. Preserve them with the raw results.
`--resume` reuses successful calls and retries only missing or recoverable
ones. Different settings, rounds or input answers require new outputs.
Generation uses upstream decoding and prompt construction with a direct
OpenAI-compatible request to retain HTTP failures. The evaluation wrapper
runs upstream `get_acc_async` with four concurrent judge workers by default
(`--workers`). For Harbor outages, keep the recorded answers and use
`harbor jobs regrade` on saved artifacts where supported. Retain the original
job and avoid repeating video generation for a judge failure. Pass the
new job directory to `--harbor` in place of the corresponding original job.

A blank Harbor file requires the single-request agent to log
`agent/mmvu_generation.json` under the trial with the source `id`,
`generation_failed: false`, `finish_reason: "stop"` and no generation error.
A missing file or missing evidence blocks parity even with `--empty-as-zero`.
Both arms score responses over 100,000 bytes zero. Refusals, filtered completions, empty length-limited
generations and a second judge truncation block publication by default.
They never trigger automatic resampling on resume. Only if agreed in advance,
add `--terminal-as-zero` to **both** task generation and evaluation and use
`--empty-as-zero` when summarizing. This scores terminal outcomes zero on
both sides. The agent must record `generation_error` as `refused` or
`empty_length` for these terminal blanks. Transport and credential failures
always block reporting. Use a fresh dataset directory after a policy change.
For example, if approved, replace the task generation and evaluation commands
above with the following inside the same Bash script. The video generation
command stays between them. The summary still requires `--empty-as-zero`.

```bash
uv run mmvu --source-dir "$MMVU_ROOT" --split parity --output-dir "$DATA" --terminal-as-zero
uv run --group upstream python scripts/generate_upstream.py --source-dir "$MMVU_ROOT" \
  --dataset "$DATA" --video-dir "$VIDEO_DIR" --model "$MODEL" \
  --output "$OUT/predictions/answers.json" --round "$ROUND" --resume
uv run --group upstream python scripts/evaluate_upstream.py --source-dir "$MMVU_ROOT" \
  --output_dir "$OUT/predictions" --eval_dir "$OUT/scored" --round "$ROUND" --resume --terminal-as-zero
```

Prepare migration controls offline from `src/mmvu` using the published
`cot_evaluation_output/gpt-4o_32frame.json` as `PUBLISHED`.

```bash
uv run python scripts/check_judge.py --source-dir "$MMVU_ROOT" \
  --published "$PUBLISHED" --inputs "$PWD/controls"
```

After approval only, score 1,000 gold answers, two deliberately wrong
answers and 942 historical predictions. Historical comparisons preserve the
archived questions and references. This is separate from the Harbor oracle.

```bash
set -euo pipefail
uv run --group upstream python scripts/evaluate_upstream.py --source-dir "$MMVU_ROOT" \
  --output_dir controls --eval_dir checked --round migration --controls --resume
uv run python scripts/check_judge.py --inputs controls --results checked/controls
```

From the adapters root after three paired runs, with an agreed blank policy:

```bash
uv run --project src/mmvu python src/mmvu/scripts/summarize_parity.py \
  --dataset datasets/mmvu-parity --metric reward --empty-as-zero \
  --original mmvu-runs/{1,2,3}/scored/predictions/answers.json \
  --harbor jobs/parity-{1,2,3}
```

## Notes & Caveats

- **Agent interface** — The task adds frame locations, “View all of them before
  you answer” and the instruction to write plain text to `/workspace/response.txt`.
  Responses over 100,000 bytes are invalid. Keep these additions out of the
  single-request model prompt.
- **Video decoding** — Use only `opencv-python-headless==4.11.0.86` on both
  sides. An amd64 frame comparison remains pending.

- **Redistribution** — [License clarification is pending](https://github.com/yale-nlp/MMVU/issues/5).
  Keep generated tasks private, including those that fetch videos remotely.
- **Empty responses** — Across published outputs, the judge accepted 277 of
  293 empty responses. Harbor scores them zero without a judge call. Applying
  this rule to the published GPT-4o 32-frame CoT run lowers accuracy from
  72.5% to 66.8%. The summary script flags empty responses for review.
- **Judge errors** — Upstream counts failed calls as wrong. Harbor records an
  infrastructure error and withholds the reward. Resolve failed trials before
  comparing scores. Judge verdicts can vary at temperature 1.0.
- **Data revisions** — Six answers changed since publication (319, 542, 738,
  744, 840, 943), along with five questions or option sets (613, 650, 834,
  889, 899). Rerun both sides on the pinned validation data.
- **Judge availability** — Check [model availability](https://developers.openai.com/api/docs/deprecations)
  before running. If the judge changes, rerun both sides with the same replacement.

## Installation / Prerequisites

- Git, Python 3.12+, [uv](https://docs.astral.sh/uv/) and Harbor 0.31.0+
- Docker with Compose v2 and about 1 GB for the local video cache
- An image-capable model for agent runs

```bash
(cd src/mmvu && uv run pytest)
```

## Troubleshooting

- **Checkout mismatch** — Use a clean checkout at the pinned commit.
- **Video download failure** — Retry the build or use `--media local`.
- **Missing judge key** — Export `MMVU_JUDGE_API_KEY` before `harbor run`.
- **Missing reward** — Inspect `verifier/infrastructure_error.json` in the trial directory.

## Citation

```bibtex
@misc{zhao2025mmvu,
  title={MMVU: Measuring Expert-Level Multi-Discipline Video Understanding},
  author={Yilun Zhao and Lujing Xie and Haowei Zhang and Guo Gan and Yitao Long and Zhiyuan Hu and Tongyan Hu and Weiyuan Chen and Chuhan Li and Junyang Song and Zhijian Xu and Chengye Wang and Weifeng Pan and Ziyao Shangguan and Xiangru Tang and Zhenwen Liang and Yixin Liu and Chen Zhao and Arman Cohan},
  year={2025},
  eprint={2501.12380},
  archivePrefix={arXiv},
  primaryClass={cs.CV},
  url={https://arxiv.org/abs/2501.12380}
}
```

## Authors & Contributions

- **Adapter:** [@harvoy](https://github.com/harvoy)
- **Benchmark:** the MMVU authors, see [Citation](#citation)
