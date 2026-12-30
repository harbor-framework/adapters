# MMVU adapter

## Overview

This adapter converts the public [MMVU validation split](https://github.com/yale-nlp/MMVU/tree/4d54223d912f498707c105ab645a921abce6e39a)
into 1,000 Harbor tasks across [583 videos](https://huggingface.co/datasets/yale-nlp/MMVU/tree/b937f414a87e9012acba49d95669020b24fa9ee9).
It covers 625 multiple-choice and 375 open-ended questions. The hidden test
split is excluded.

## What is MMVU?

[MMVU](https://arxiv.org/abs/2501.12380) tests video understanding across
27 subjects in science, healthcare, engineering and the humanities.
A model answers each question from sampled frames. GPT-4o compares its
response with the reference answer. The metric is accuracy.

## Adapter Features

- The image build checks the video hash and samples 32 JPEGs by default.
  Only the frames reach the agent image.
- The agent receives the question, reads frames from `/workspace/frames/` and
  writes its answer to `/workspace/response.txt`.
- A separate verifier uses the upstream GPT-4o prompts and schema
  (temperature 1.0, 128 output tokens). The offline mock is for testing only.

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
(cd src/mmvu && uv run mmvu --output-dir ../../datasets/mmvu --limit 2)
harbor run -c src/mmvu/run_mmvu.yaml
```

Use a fresh `datasets/mmvu` directory. The configuration runs every task in it.

For a paid GPT-4o oracle run, supply a separate verifier key.

```bash
export MMVU_JUDGE_API_KEY="<your OpenAI key>"
(cd src/mmvu && uv run mmvu --judge openai --output-dir ../../datasets/mmvu-gpt4o)
harbor run -p datasets/mmvu-gpt4o -a oracle
```

## Usage: Create Task Directories

From the repository root, generate all 1,000 tasks with the offline mock.

```bash
(cd src/mmvu && uv run mmvu --output-dir ../../datasets/mmvu)
```

Use `--overwrite` to regenerate tasks or choose a new `--output-dir` when changing options.

| Option | Purpose |
|--------|---------|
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
| Oracle with the GPT-4o judge | 1,000/1,000 scored 1.0, no exceptions |
| Mock oracle | 1,000/1,000 scored 1.0 |
| No-op | 1,000/1,000 scored 0 |
| Mock oracle with remote downloads | 20/20 passed |
| Sampled JPEGs | Byte-identical to upstream for all 583 videos on macOS and Linux |
| Both prompt variants and judge requests | Matched upstream for all 1,000 questions |

Set `MMVU_ROOT` to the absolute path of the pinned checkout and `VIDEO_DIR`
to the local video cache. Generate the full mock split before validation.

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

Configure [upstream credentials](https://github.com/yale-nlp/MMVU/blob/4d54223d912f498707c105ab645a921abce6e39a/acc_evaluation.py#L46-L48) separately.
Set `MODEL` to the upstream model ID, `HARBOR_MODEL` to its Harbor equivalent and `AGENT`
to the agreed agent. Run from the adapters repository root with the paid
dataset above. Use a distinct `ROUND` for each paired run.

```bash
ROUND=1
(
  set -e
  evaluator="$PWD/src/mmvu/scripts/evaluate_upstream.py"
  cd "$MMVU_ROOT"
  python3 main.py --model "$MODEL" --prompt cot --data_path data/validation.json \
    --total_frames 32 --max_num -1 --output_dir "outputs-$ROUND"
  python3 "$evaluator" --output_dir "outputs-$ROUND/validation_cot" \
    --eval_dir "processed-$ROUND"
)
harbor run -p datasets/mmvu-gpt4o -a "$AGENT" -m "$HARBOR_MODEL" \
  --job-name "parity-$ROUND"
```

The wrapper runs upstream `acc_evaluation.py` and records `judge_failed` on each
result before a missing verdict becomes a wrong answer. Inspect failed IDs and
re-evaluate the affected outputs in a fresh `--eval_dir` (upstream skips cached
files). The summary rejects duplicate task IDs and failed verdicts for
nonempty responses. With `--empty-as-zero`, empty responses always score zero
regardless of the judge. For older files,
a wrong answer with a nonempty response and no extraction needs re-evaluation
because the file cannot distinguish a failed call from a genuine miss.

After three runs, compare means, sample SEM and run ranges. Use
`--empty-as-zero` only if both sides agree to score empty responses zero.

```bash
python3 src/mmvu/scripts/summarize_parity.py --metric reward --empty-as-zero \
  --original "$MMVU_ROOT"/processed-{1,2,3}/validation_cot/"${MODEL##*/}_32frame.json" \
  --harbor jobs/parity-{1,2,3}
```

## Notes & Caveats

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
