# Reproduce GSM8K parity

Generate the panel from the adapter directory with Python 3.12. For offline verification, obtain access via the [HF index](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/389), download its pinned revision, and run `shasum -a 256 -c SHA256SUMS` at the snapshot root. Set `SNAPSHOT` to that directory.

```bash
uv run --locked gsm8k --split parity --output-dir runs/panel
tar -czf runs/panel.tar.gz -C runs/panel .
python3.12 verify_parity.py runs/panel.tar.gz --evidence "$SNAPSHOT/adapters/gsm8k" --export runs/requests
```

The checker reconstructs the 132 request bodies, verifies both responses and native receipts for each of three rounds, and recomputes the percentages and sample SEM. Use a fresh export directory. The original task digests are in `builds/paired.json`. The resource and cleanup update changes the digests in `builds/review.json` without changing the prompts or grading logic. The private snapshot keeps earlier CSV files in `evidence/` and their audit scripts in `history/`. They are excluded from these three rounds.

## Repeat generation

Use `gpt-4.1-mini-2025-04-14`, no tools, one user turn, temperature 0 and a 768-token budget. See [paired runner commands](PARITY.md) for the original and Harbor runners. Keep all scored replies, including zeroes. Reconcile missing requests before retrying infrastructure failures. Report CLI trials separately.
