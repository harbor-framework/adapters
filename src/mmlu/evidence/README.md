# MMLU evidence

The [public paired records](https://huggingface.co/datasets/steinwang/harbor-parity-gsm8k-mmlu-public/tree/6493b3ae65c266b7aa580ca314ba307570b3ca20/adapters/mmlu) cover three rounds of 570 tasks per side. Follow [the reproduction guide](../REPRODUCE.md) to verify the checksums and scores offline.

The earlier mixed-date recovery series and CLI trials are separate from these measurements. Neither enters the public score archive.

## Aggregate attempt ledger

| Series | Coverage | Treatment |
| --- | --- | --- |
| Historical, 2026-11-27 and 2026-12-18 | 3,403 retained replies plus 17 missing replies across 16 task-round pairs | Excluded in full to avoid pooling collection dates and recovery conditions. Server execution of interrupted requests was unknown. |
| Zero-shot reference, 2026-12-20 | 1,715 sends, 1,710 replies | Four interrupted sessions and one HTTP redirect yielded no usable reply. Only those five requests were retried. |
| Independent sample for Harbor replay, 2026-12-20 | 1,714 sends, 1,710 replies | Four interrupted sessions yielded no usable reply. Only those four requests were retried. |

The private audit found 3,420 distinct response IDs across both sides. All 293 truncated non-choices scored zero (146 reference, 147 Harbor). The public score records omit provider IDs and raw receipts, so they support recomputation of scores but cannot independently establish request identity. The [canonical discussion](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/390) is an index. It does not contain a canonical copy of the artifacts.

## Independent checks on the updated tasks

- On 2026-12-21, all 14,042 unique task digests matched [Registry #394](https://github.com/harbor-framework/harbor-datasets/pull/394). Harbor 0.30.0 recorded Oracle reward 1 on 14,042/14,042 and NOP reward 0 on 14,042/14,042.
- The standard CLI sample retained the previous ten smoke tasks and filled uncovered subjects with the first available panel task per subject. All three rounds used the same 57 tasks. For three submitted answers (one per round) only native grading was recovered after a disconnect or verifier startup timeout. No model answer was replaced. All three earned 1.
- The public summaries exclude individual agent trajectories, raw verifier records and operational identifiers.
