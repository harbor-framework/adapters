# MMLU paired evaluation

All three rounds cover the same 570 tasks. Original accuracy was 77.84% ± 0.31 pp and Harbor accuracy was 78.54% ± 0.41 pp (sample SEM). The protocol is preliminary. [Adapter PR](https://github.com/harbor-framework/adapters/pull/163) · [Source snapshot](https://github.com/stein-wang0226/harbor-benchmark-adapters-source/tree/parity-20261219/src/mmlu) · [Experiment record](parity_experiment.json)

## Verify without model access

Download the [test archive](https://huggingface.co/datasets/steinwang/mmlu-harbor/resolve/parity-20261219/test-tasks.tar.gz) and run the following command from the directory containing this guide with Python 3.12.

```sh
python3 verify_parity.py test-tasks.tar.gz --export requests
```

Use a fresh export directory or omit the export option. The script reconstructs exact Chat Completions request bodies from task instructions, checks SHA-256 against both sides, and recomputes the statistics from recorded rewards. It makes no API calls and does not rerun containers.

## Repeat the experiment

Use Harbor 0.27.0 and `mmlu-answer-replay@0.1.0`. Send each exported JSON body independently on each side to the same provider. Use `gpt-4.1-mini-2025-04-14`, one user turn, no system message or tools, temperature 0 and `max_completion_tokens=4`. Preserve each response, including errors in the answer format. Record transport failures separately. Model outputs can vary even at temperature zero.

The November 27 panel contains ten items per subject. The December 18 recovery retained all 3,403 existing responses and filled 17 empty slots. For each round score the original response by exact uppercase letter with optional LF or CRLF. For Harbor map the SHA-256 hex digest of each instruction.md to the independent response in a JSON object. Pass its file path as answers_path to mmlu.replay:AnswerReplayAgent and run the frozen tasks with Docker or Podman. Compare the returned native rewards with the [trial index](evidence/native.csv). The [paired log](evidence/inference.csv) uses JSON-encoded completions. The [audit](https://github.com/stein-wang0226/harbor-benchmark-adapters-source/tree/parity-20261219/src/mmlu/evidence/README.md) describes the recovery. This measures matched generation. The canonical five-shot likelihood protocol remains separate.
