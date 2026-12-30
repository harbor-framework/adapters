# Reproduce MMLU comparisons

## Shipped-instruction comparison

Run from `src/mmlu`. Set `MMLU_SOURCE` to the directory of 57 original test CSVs or its parent. The [runner](src/mmlu/paired.py) checks the pinned test digest, frozen panel and generated instructions. The reference prompt comes from [the CSV harness](src/mmlu/original.py). On the Harbor side, `InstructionAgent.run` checks the exact UTF-8 bytes against `instruction.md` and sends the instruction supplied by Harbor, including its final newline. It uploads the response to `/app/output/answer.txt` for separate verification. Null or missing text becomes an empty file. No trimming or answer extraction is applied.

Both requests use one user turn, `gpt-5.6-luna` as reported by the endpoint, temperature 0, low reasoning effort, a 1,024-token completion budget and no tools. The different output instructions test sensitivity to file submission. This zero-shot comparison cannot establish equivalence to upstream five-shot likelihood scoring.

### Check existing requests without inference

Build a fresh panel and download the [December 27 audit](https://huggingface.co/datasets/steinwang/harbor-parity-gsm8k-mmlu-public/tree/809e999a3a0227392891a0cc081c6758a0ae194d/adapters/mmlu/paired-audit-20261227) once. With dependencies and inputs on disk, the last command runs offline without Docker or a model key.

```bash
set -e
uv run --locked mmlu --source "$MMLU_SOURCE" --split parity --output-dir runs/paired-panel
SNAPSHOT="$(mktemp -d)"
hf download steinwang/harbor-parity-gsm8k-mmlu-public --repo-type dataset \
  --revision 809e999a3a0227392891a0cc081c6758a0ae194d \
  --include 'adapters/mmlu/paired-audit-20261227/*' --local-dir "$SNAPSHOT"
AUDIT="$SNAPSHOT/adapters/mmlu/paired-audit-20261227"
(cd "$AUDIT" && echo '272a378dd4726f7784fa38290bbf6af137831c05a3861123db9773f23ed9e329  SHA256SUMS' | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS)
uv run --locked python -m mmlu.paired --source "$MMLU_SOURCE" --panel runs/paired-panel \
  --audit "$AUDIT/paired-scores.csv"
```

This checks both canonical request hashes and the normalized scores for 570 pairs in round 1 and the first 207 in round 2. The records predate this runner. Hashes cannot authenticate server execution. Five round-2 pairs were graded offline after timeouts. Keep the partial round separate.

### Collect a new pair of runs

This step makes paid requests. Start Docker and set `MMLU_CHAT_URL` to the full HTTPS chat completions URL and `MMLU_API_KEY` in the host environment. Use a private directory outside the repository for `RUNS`. The runner stores raw responses. Each fresh pair makes two calls in sequence. Start with five questions across subjects.

```bash
uv run --locked python -m mmlu.paired --source "$MMLU_SOURCE" --panel runs/paired-panel \
  --live "${RUNS:?}/pilot" --limit 5
```

Inspect both prompts, replies, submitted files and rewards before scaling up. For a separate full round, use `--live "$RUNS/round-1" --limit 570` (1,140 requests). Review any gap before adding rounds. Keep one directory per round. Rerunning the same command skips completed pairs and reuses received responses for interrupted trials. A recorded request without a saved response stops the run for reconciliation. Keep invalid and wrong replies in the scores.

## Historical chat replay

The following commands reproduce only the older GPT-4.1-mini control. Both model requests asked for a chat letter. Use the paired runner above to test the shipped instruction.

Download the [public evidence](https://huggingface.co/datasets/steinwang/harbor-parity-gsm8k-mmlu-public/tree/6493b3ae65c266b7aa580ca314ba307570b3ca20/adapters/mmlu) with the Hugging Face CLI. No account, model key or inference run is required to check these scores. From the adapter directory, use Python 3.12 and a fresh output directory.

```bash
set -e
SNAPSHOT="$(mktemp -d)"
hf download steinwang/harbor-parity-gsm8k-mmlu-public --repo-type dataset \
  --revision 6493b3ae65c266b7aa580ca314ba307570b3ca20 \
  --include 'adapters/mmlu/*' --local-dir "$SNAPSHOT"
EVIDENCE="$SNAPSHOT/adapters/mmlu"
(cd "$EVIDENCE" && echo '2515009af8f050205f680fdf9851938e686e74a802e5f6b1cf8cb4bcfa824bb1  SHA256SUMS' | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS)
uv run --locked mmlu --split parity --output-dir runs/panel
tar -czf runs/panel.tar.gz -C runs/panel .
python3.12 verify_parity.py runs/panel.tar.gz --evidence "$EVIDENCE" --export runs/requests
```

Panel generation may download the public dataset. With the panel archive and evidence on disk the checker runs offline. It reconstructs the request hashes, checks each prediction against the panel reference, compares Harbor answer hashes and verifier rewards, and recomputes both sides’ three percentages and sample SEM.

MMLU publishes exact A–D predictions. The 293 truncated non-choices across both sides are null and score zero. The checker compares completion hashes against all 12 accepted byte strings (A–D alone, with LF or with CRLF). Full completions, operational metadata, agent trajectories and historical CSVs are excluded. Completion hashes support comparison with retained originals. The paired task digests predate the resource and pre-grading cleanup changes. The prompts are unchanged. The file grader now uses the same exact-letter rule as the reference scorer.

The checker pins two independent SHA-256 summaries. One covers the historical map of task names to paired digests. The other covers the rebuilt panel's paths and file hashes. The two builds differ in `task.toml`, `tests/test.sh` and `tests/grade.py`. The grader handles invalid submission paths and rejects whitespace padding or extra line endings. Rechecking the saved records did not change any reported reward. An offline check verifies the submitted records against these pins. It cannot prove independent sampling from public hashes alone.

When a private evidence directory includes `builds/paired.json`, the checker also verifies replayed bytes against the retained response and the native file proof. It recalculates each reward from the raw reply or submission and the pinned panel gold before aggregating. Both paths check the historical task digests and the rebuilt panel fingerprint.

### Historical generation

The [reference harness](src/mmlu/original.py) reconstructs the modified original side from the pinned CSVs independently of task templates. From this adapter directory, set `MMLU_SOURCE` to the test CSV directory or its parent. Export once and compare with the panel requests above.

```bash
uv run --locked python -m mmlu.original --source "$MMLU_SOURCE" --export runs/reference
diff -qr runs/reference runs/requests
```

Use `gpt-4.1-mini-2025-04-14`, no tools, one user turn, temperature 0 and a 4-token budget. For each task, send its exported JSON body independently on both sides. Use the original reply for exact-letter scoring. Map the SHA-256 of each task instruction to the unmodified second reply in a JSON object and supply its path as `answers_path` to `mmlu.replay:AnswerReplayAgent`. Use a fresh job directory per round. Keep all scored replies, including zeroes. Reconcile missing requests before retrying infrastructure failures. Report CLI trials separately.

For each round, save the first side as a JSON object mapping all 570 IDs to unmodified reply strings. Run the following command with the corresponding file. It accepts the gold letter alone or followed by LF or CRLF. Preserve invalid completions, which score zero.

```bash
uv run --locked python -m mmlu.original --source "$MMLU_SOURCE" --responses runs/original-round-1.json
```

For the second side use the same independent request settings and the [native replay agent](src/mmlu/replay.py). Follow the [attempt and control summary](evidence/README.md) when comparing results.

## Live instruction follow-up

Use the panel archive built above. The follow-up used the preceding grader at `6ba7b2f`. Every instruction, gold letter and other task file matches the current build except `tests/grade.py`. To check the public tables and export all 1,710 single-turn request bodies, run these commands from the adapter directory.

```bash
LIVE_SNAPSHOT="$(mktemp -d)"
hf download steinwang/harbor-parity-gsm8k-mmlu-public --repo-type dataset \
  --revision 4651ada3d3936d32cb9c338612368950e51626ad \
  --include 'adapters/mmlu/live-20261226/*' --local-dir "$LIVE_SNAPSHOT"
LIVE="$LIVE_SNAPSHOT/adapters/mmlu/live-20261226"
(cd "$LIVE" && echo '6d98a37a33f4d8e4580ca3f43a58921a6db8a50ae57c42f1ed832dd2317df995  SHA256SUMS' | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS)
python3.12 verify_live.py runs/panel.tar.gz --evidence "$LIVE" --export runs/live-requests
```

The checker compares the canonical JSON request hashes, verifies each normalized answer against its gold letter, joins CLI and reference rows by ID, and checks that the follow-up IDs exactly match the invalid tool submissions. These tables cannot establish server execution, raw response content or sampling independence. The [evidence notes](https://huggingface.co/datasets/steinwang/harbor-parity-gsm8k-mmlu-public/blob/4651ada3d3936d32cb9c338612368950e51626ad/adapters/mmlu/live-20261226/README.md) describe the fields and exclusions.

To repeat the protocol, use a compatible chat-completions endpoint serving the reported model. Keep the model response for each request and preserve every zero. Use the exported bodies without a system message. All three conditions used one user turn. Use the original scorer above for `*.original.json`. For each of the other two, make the call inside a fresh Harbor trial after checking the task instruction against the user message, then let the separate offline verifier grade the file.

- For `*.direct.json`, write the full message content to `/app/output/answer.txt` without adding a newline. Map missing or null content to an empty string.
- For `*.tool.json`, require exactly one `write_answer` call with JSON arguments containing only `answer`, a string equal to A, B, C or D. Write that letter alone. Leave the file missing for all other replies. Keep the original table immutable. If reproducing the diagnostic, send the same body once in a fresh trial for each invalid call only, saving results separately.
- For the independent CLI run, use Harbor 0.30.0 with Docker, mini-swe-agent 3.1.0 and model `openai/gpt-5.6-luna`. Set the agent step limit to 15 and use its own generation settings. We used a preinstalled agent and a local endpoint bridge. Docker reused built images across fresh containers. The CLI interactions cannot be reconstructed from the single-turn requests.

Only complete rounds are reported. Pilots and partial rounds are excluded. A retained response was reused for grading if available. A tool request timed out while reading, so server-side generation counts are uncertain. A TLS handshake failure before HTTP submission was resumed during the anomaly check. No received response was replaced based on its score.
