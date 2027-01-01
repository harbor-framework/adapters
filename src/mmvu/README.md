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

Use absolute paths and the adapter environment with the upstream dependency
group. Configure the OpenAI SDK credentials for the video model separately
from `MMVU_JUDGE_API_KEY`. Set `AGENT` and `HARBOR_MODEL` once agreed.
Use a new output path per round. Use the same `--judge-model` on both sides
if overriding the default.

```bash
ROUND=1
DATA="$PWD/datasets/mmvu-parity"
(
  set -e
  cd src/mmvu
  uv run mmvu --source-dir "$MMVU_ROOT" --split parity --output-dir "$DATA"
  uv run --group upstream python scripts/generate_upstream.py \
    --source-dir "$MMVU_ROOT" --dataset "$DATA" --video-dir "$VIDEO_DIR" \
    --model "$MODEL" --output "$MMVU_ROOT/outputs-$ROUND/validation_cot/answers.json"
  evaluator="$PWD/scripts/evaluate_upstream.py"
  project="$PWD"
  cd "$MMVU_ROOT"
  uv run --project "$project" --group upstream python "$evaluator" \
    --output_dir "outputs-$ROUND/validation_cot" --eval_dir "processed-$ROUND"
)
harbor run -p "$DATA" -a "$AGENT" -m "$HARBOR_MODEL" --job-name "parity-$ROUND"
```

The generation wrapper uses upstream video decoding, prompt construction and
the OpenAI-compatible request helper before failures collapse to empty strings.
A missing reply or non-text result sets `generation_failed`. Rerun failed IDs
and retain original logs. Legacy blanks without success evidence also block
aggregation. Only confirmed blank text qualifies for `--empty-as-zero`.

The evaluator calls upstream `get_acc_async` with the shared Harbor judge
transport and refuses existing result directories. It skips failed and empty
generations. Rejudge saved answers after outages. A refusal or truncation
is marked separately and stays unscored pending a common policy.

To prepare the judge migration check **offline**, run from `src/mmvu` with
`PUBLISHED` pointing to `cot_evaluation_output/gpt-4o_32frame.json`.

```bash
uv run python scripts/check_judge.py --source-dir "$MMVU_ROOT" \
  --published "$PUBLISHED" --inputs "$MMVU_ROOT/controls"
```

This prepares 1,000 gold answers, two deliberately wrong answers and 942
nonempty published predictions using their archived questions and references.
After approval, run the evaluator with `--output_dir controls --eval_dir checked`
from the upstream checkout. Compare with `scripts/check_judge.py --inputs
"$MMVU_ROOT/controls" --results "$MMVU_ROOT/checked/controls"`. This judge-only
check is separate from the full Harbor oracle. No video inference is needed.

After three runs, compare means, sample SEM and run ranges. Use
`--empty-as-zero` only if both sides agree to score empty responses zero.

```bash
python3 src/mmvu/scripts/summarize_parity.py --metric reward --empty-as-zero \
  --original "$MMVU_ROOT"/processed-{1,2,3}/validation_cot/answers.json \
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
