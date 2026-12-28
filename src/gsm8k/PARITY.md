# GSM8K paired evaluation

Both sides use one independent Chat Completions request with identical settings, no system message and no tools. The user message contains the pinned question followed by the shared completion-format instruction. The original runner applies OpenAI's pinned scorer. The live Harbor agent removes the file instruction and submits the extracted answer. The archived evaluation made both independent requests first, then replayed the second answer through the native verifier. The upstream calculator-enabled sampler is separate.

Use the same 132 test tasks in three paired rounds. The earlier 1,319-task run is historical. For a custom smoke check, pass the same explicit IDs to both commands. An explicit selection overrides the split.

From the adapters repository root, prepare the exact inputs.

```bash
mkdir -p runs/gsm8k-parity
revision=3101c7d5072418e28b9008a6636bde82a006892c
upstream="https://raw.githubusercontent.com/openai/grade-school-math/$revision/grade_school_math"
curl -fsS "$upstream/data/test.jsonl" -o runs/gsm8k-parity/test.jsonl
curl -fsS "$upstream/dataset.py" -o runs/gsm8k-parity/dataset.py
uv run --project src/gsm8k --locked gsm8k --split parity \
  --source runs/gsm8k-parity/test.jsonl \
  --output-dir datasets/gsm8k-parity
```

Create `runs/gsm8k-parity/profile.json` with `{"model":"gpt-4.1-mini-2025-04-14","temperature":0,"max_completion_tokens":768,"timeout_seconds":120}`. Allow time for the answer write within the task's 600-second agent deadline. Provide `GSM8K_PARITY_BASE_URL` ending at the Chat Completions API prefix and `GSM8K_PARITY_API_KEY` in the host environment. Keep both sides on the same endpoint. The runner checks the returned model revision and records the raw completion, request SHA-256, finish reason and available usage. Credentials stay in the environment.

```bash
uv run --project src/gsm8k --locked python -m gsm8k.parity \
  --source runs/gsm8k-parity/test.jsonl --scorer runs/gsm8k-parity/dataset.py \
  --profile runs/gsm8k-parity/profile.json --split parity \
  --output runs/gsm8k-parity/original-round1.jsonl
uv run --project src/gsm8k --locked harbor run -c src/gsm8k/parity-config.example.yaml
```

The original runner writes an append-only JSONL ledger on POSIX. Each request has a durable
`started` row followed by `scored` or an exception type in `failed`. On failure the command
stops. Inspect the last attempt and reconcile any in-flight request with the provider.
For a confirmed missing response, repeat the original command with the same inputs and
`--resume`. This validates existing request and source hashes and recomputes recorded scores
before sending anything. A new attempt increments the attempt number. Only count `scored`
rows, including zeros. A refusal or malformed text is a scored response. Keep a separate
ledger for each repetition. A truncated line requires manual reconciliation.

Repeat with distinct original output names and Harbor job names for rounds 2 and 3. The default split is test. Use `--split parity` on both commands for the fixed panel. Check request hashes and task IDs before comparing scores.

## Native CLI checks

See [the separate Debian file-writing check](README.md#comparison-with-original-benchmark-parity) and [offline verification](REPRODUCE.md). Standard Agent trials are excluded from the paired metric.
