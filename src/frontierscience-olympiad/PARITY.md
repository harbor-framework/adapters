# FrontierScience-Olympiad reproducibility record

## Inputs and environment

Run from the adapter root in a dedicated environment. Use absolute paths outside the checkout for the source, binaries and private logs. The benchmark is [openai/frontierscience at 25ed67d](https://huggingface.co/datasets/openai/frontierscience/tree/25ed67db7da8f4591484e764008ff585544f5a30), `olympiad/test.jsonl`, SHA-256 `450e7fceb53c8140283a752f0d62a3abc69a85e252d4dbbd5d9dfbfb762db4e4`. Preserve the upstream no-training notice.

```bash
uv venv --python 3.13 .venv-parity
source .venv-parity/bin/activate
uv pip install harbor==0.29.0 inspect-ai==0.3.298 openai==3.76.1
export FSO_SOURCE=/absolute/path/to/olympiad/test.jsonl
export FSO_RUNS=/absolute/path/to/new-private-run
umask 077
mkdir -p "$FSO_RUNS"
parity/images/build.sh /absolute/path/to/claude /absolute/path/to/wheelhouse
```

The second build argument is optional. Without it, the builder downloads the 85 locked wheels from the configured Python package index in a Linux amd64 Python 3.12 container. Supply the official standalone Claude Code 2.1.352 Linux x64 binary yourself. The script checks its SHA-256, builds `fso-claude:2.1.352` and `fso:judge` on the selected Docker daemon and does not redistribute the binary. Use a dedicated daemon; building assigns these local tags. Both images use the same Python base digest. Inspect verifies the preinstalled CLI version before falling back to installation. The agent and verifier task Dockerfiles are the prebuilt variants, not the portable registry defaults.

## Matched settings

- Claude Code 2.1.352 on both sides, model `deepseek-ai/DeepSeek-V4.1-Flash-1214`, checkpoint `1589ebaad349c28fa53ee02584ff0b48c1728522`, served as `deepseek-flash`. Anthropic Messages streaming and tool use are required. The run used vLLM 0.35.0, four TP8 replicas on 32 H20s, CPU-offloaded Engram, context 131072, 8192 batched tokens, 0.93 memory target, 48 sequences per replica (12 in pilot), `deepseek_v41` tokenizer, tool and reasoning parsers. The gateway selected the least active replica, breaking ties by cumulative requests.
- `DEEPSEEK_BASE_URL` is the container-reachable service root, without `/v1/messages`. Set `DEEPSEEK_API_KEY` to a solver-only token and `DEEPSEEK_MODEL=deepseek-flash`. No external solver fallback. `JUDGE_BASE_URL` is the OpenAI-compatible API base including its version, and `JUDGE_API_KEY` is a different, judge-only credential. Use a secret manager. Never put keys into commands, images or reports. The host Inspect scorer and isolated Harbor verifier use the configured judge via Chat Completions, not Responses.
- Same appended prompt, workspace `/workspace`, 1 CPU, 2048 MiB, no WebSearch or WebFetch, 1080 s setup and 3600 s solver limits. The runner unsets `CLAUDE_CODE_MAX_OUTPUT_TOKENS` and `MAX_THINKING_TOKENS`; no explicit temperature or turn limit override. Keep the CLI and serving defaults fixed. See `parity/original/claude_code.py` for flags. The verifier timeout is 900 s. Infrastructure retries are limited to three. `FSO_N` sets the concurrency per arm (default 32).

## Reproduce and verify

```bash
python parity/test_answer.py
python parity/test_report.py
python parity/test_judge.py
parity/run.sh full prepare
python parity/test_score.py "$FSO_SOURCE" "$FSO_RUNS/tasks-full"
FSO_N=8 parity/run.sh full nop
FSO_N=8 parity/run.sh full oracle
parity/run.sh pilot prepare
FSO_N=10 parity/run.sh pilot inspect 1
FSO_N=10 parity/run.sh pilot harbor 1
python parity/report.py "$FSO_RUNS" pilot 1
```

The recorded controls used an unmodified slim agent base and preinstalled verifier before solver deployment. The commands above use the prebuilt evaluation images. The pilot takes the first 5 physics, 4 chemistry and 1 biology samples sorted by Inspect ID within each subject. Inspect scored 5/10 and Harbor 7/10. It is excluded from the full results.

For a new run, review the first full pair before scaling. Use distinct run indices. Where running concurrently, provide an independent daemon with the same images to each arm, with access to the same host paths. The following function runs a pair and checks both exits:

```bash
run_pair() {
  parity/run.sh full inspect "$1" & left=$!
  parity/run.sh full harbor "$1" & right=$!
  status=0
  wait "$left" || status=1
  wait "$right" || status=1
  return "$status"
}
run_pair 1 && python parity/report.py "$FSO_RUNS" full 1
# After auditing pair 1:
run_pair 2 && run_pair 3 && python parity/report.py "$FSO_RUNS" full 3
```

Recorded schedule on 2026-12-29 (UTC+8): after the paired pilot, the first full pair started at 18:26:11. Once initial paired grading was healthy, pairs 2 and 3 started at 18:27:33 and 18:27:53, **before pair 1 finished**. This differs from the sequential review gate above. All six jobs used separate Docker daemons, 32 concurrent trials per arm, and independent output directories. No score-based selection or trial replacement. The last job ended at 19:04:51.

## Validation and results

`parity/report.py` requires the same complete set of unique IDs, valid binary rewards and separate Harbor verifiers. It uses Harbor 0.29.0's known error policies, never converts exceptions to zero and reports retained exceptions explicitly. In Harbor pair 1, `fso-chemistry-2b54cb836515ae2c` exceeded its output budget and left no answer. The verifier assigned zero with `reward_valid=true`. The old summary rejected all exceptions; the corrected summary reproduces the native job means without changing any trial.

Full scores (Inspect / Harbor): 77/75, 77/80 and 77/74 out of 100. Mean ± sample SEM across runs: 77.00 ± 0.00 and 76.33 ± 1.86 percentage points. The closed ranges [77,77] and [74,80] overlap. Agreement was 274/300: physics 142/150, chemistry 111/120, biology 21/30. The two arms scored 121/119, 100/99 and 10/11 respectively by subject. These are repeated trials on 100 questions, not 300 independent questions. Neither range overlap nor zero observed SEM establishes identical per-task behavior. The three pairs had 5/3, 3/6 and 6/3 Inspect-only/Harbor-only successes. Review the per-ID differences printed by the report.

Do not publish raw logs, archives, model weights, access tokens or internal network configuration.

## Full parity cost

The six runs covered 600 trials and 1,467 successful solver HTTP responses. The 32 H20 GPUs were allocated for 2,322 seconds (20.64 GPU-hours), including 2,261 seconds of inference (20.10 GPU-hours). This measures allocation time, not GPU utilization. The estimated compute and grading cost is 20.64 times the hourly rate per H20 plus judge charges. Neither rate nor the billed total was available, so USD cost remains unknown. Setup, the pilot and controls are excluded.

Set `JUDGE_MODEL` to the model ID without a provider prefix. Use the same OpenAI-compatible model on both sides. The original judge deployment is undisclosed, so scores may vary.
