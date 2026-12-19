# GSM8K paired evaluation

The first paired test run scored 1,233/1,319 (93.48%) on the original side and 1,235/1,319 (93.63%) on Harbor. One run cannot estimate SEM. The protocol is preliminary. [Adapter PR](https://github.com/harbor-framework/adapters/pull/150) · [Source snapshot](https://github.com/stein-wang0226/harbor-benchmark-adapters-source/tree/parity-20261219/src/gsm8k) · [Experiment record](parity_experiment.json)

## Verify without model access

Download the [test archive](https://huggingface.co/datasets/steinwang/gsm8k-harbor/resolve/parity-20261219/test-tasks.tar.gz) and run the following command from the directory containing this guide with Python 3.12.

```sh
python3 verify_parity.py test-tasks.tar.gz --export requests
```

Use a fresh export directory or omit the export option. The script reconstructs exact Chat Completions request bodies from task instructions, checks SHA-256 against both sides, and recomputes the statistics from recorded rewards. It makes no API calls and does not rerun containers.

## Repeat the experiment

Use Harbor 0.27.0 and `gsm8k-paired-chat@0.1.0`. Send each exported JSON body independently on each side to the same provider. Use `gpt-4.1-mini-2025-04-14`, one user turn, no system message or tools, temperature 0 and `max_completion_tokens=768`. Preserve each response, including errors in the answer format. Record transport failures separately. Model outputs can vary even at temperature zero.

The November 29 run used the full test split with two independent completions per item. The agent replayed the captured Harbor response. The original scorer uses the first answer marker. The Harbor verifier grades the extracted answer file. The calculator-enabled upstream sampler is a distinct protocol. [Scorer and live runner instructions](https://github.com/stein-wang0226/harbor-benchmark-adapters-source/tree/parity-20261219/src/gsm8k/PARITY.md) · [Per-task scores and response digests](evidence/scores.csv). Trial hashes refer to the archived trial.json extracts. Raw traces are retained separately.
