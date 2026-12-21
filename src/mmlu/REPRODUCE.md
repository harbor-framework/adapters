# Reproduce MMLU parity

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

MMLU publishes exact A–D predictions. The 293 truncated non-choices across both sides are null and score zero. The checker compares their completion hashes against all four valid letters. Full completions, operational metadata, agent trajectories and historical CSVs are excluded. Completion hashes support comparison with retained originals. The paired task digests predate the resource and pre-grading cleanup changes. The prompt and scoring rules are unchanged.

The checker pins two independent SHA-256 summaries. One covers the historical map of task names to paired digests. The other covers the rebuilt panel's paths and file hashes. The two builds differ in `task.toml` and `tests/test.sh`. An offline check verifies the submitted records against these pins. It cannot prove independent sampling from public hashes alone.

## Repeat generation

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
