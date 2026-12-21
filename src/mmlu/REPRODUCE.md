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

## Repeat generation


Use `gpt-4.1-mini-2025-04-14`, no tools, one user turn, temperature 0 and a 4-token budget. For each task, send its exported JSON body independently on both sides. Use the original reply for exact-letter scoring. Map the SHA-256 of each task instruction to the unmodified second reply in a JSON object and supply its path as `answers_path` to `mmlu.replay:AnswerReplayAgent`. Use a fresh job directory per round. Keep all scored replies, including zeroes. Reconcile missing requests before retrying infrastructure failures. Report CLI trials separately.
