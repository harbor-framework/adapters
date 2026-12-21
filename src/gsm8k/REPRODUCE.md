# Reproduce GSM8K parity

Download the [public evidence](https://huggingface.co/datasets/steinwang/harbor-parity-gsm8k-mmlu-public/tree/6493b3ae65c266b7aa580ca314ba307570b3ca20/adapters/gsm8k) with the Hugging Face CLI. No account, model key or inference run is required to check these scores. From the adapter directory, use Python 3.12 and a fresh output directory.

```bash
set -e
SNAPSHOT="$(mktemp -d)"
hf download steinwang/harbor-parity-gsm8k-mmlu-public --repo-type dataset \
  --revision 6493b3ae65c266b7aa580ca314ba307570b3ca20 \
  --include 'adapters/gsm8k/*' --local-dir "$SNAPSHOT"
EVIDENCE="$SNAPSHOT/adapters/gsm8k"
(cd "$EVIDENCE" && echo 'cbf714f1b856238c890aa9599c564d2c33937ae7c7a56e0d4e73b390e320913f  SHA256SUMS' | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS)
uv run --locked gsm8k --split parity --output-dir runs/panel
tar -czf runs/panel.tar.gz -C runs/panel .
python3.12 verify_parity.py runs/panel.tar.gz --evidence "$EVIDENCE" --export runs/requests
```

Panel generation may download the public dataset. With the panel archive and evidence on disk the checker runs offline. It reconstructs the request hashes, checks each prediction against the panel reference, compares Harbor answer hashes and verifier rewards, and recomputes both sides’ three percentages and sample SEM.

GSM8K publishes the number extracted from the first answer marker. The omitted free-form text prevents independent re-extraction of that number. Full completions, operational metadata, agent trajectories and historical CSVs are excluded. Completion hashes support comparison with retained originals. The paired task digests predate the resource and pre-grading cleanup changes. The prompt and scoring rules are unchanged.

The checker pins two independent SHA-256 summaries. One covers the historical map of task names to paired digests. The other covers the rebuilt panel's paths and file hashes. The two builds differ in `task.toml` and `tests/test.sh`. An offline check verifies the submitted records against these pins. It cannot prove independent sampling from public hashes alone.

## Repeat generation

Use `gpt-4.1-mini-2025-04-14`, no tools, one user turn, temperature 0 and a 768-token budget. See [paired runner commands](PARITY.md) for the original and Harbor runners. Keep all scored replies, including zeroes. Reconcile missing requests before retrying infrastructure failures. Report CLI trials separately.
