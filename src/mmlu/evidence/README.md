# Historical MMLU recovery audit

The [private evidence snapshot](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/390) preserves the earlier inference and native CSV files under `adapters/mmlu/evidence/`. After obtaining access, run `python3.12 -m unittest discover -s history/tests` from the downloaded `adapters/mmlu` directory. This checks the earlier mixed-date recovery series.

See [REPRODUCE.md](../REPRODUCE.md) for the three new paired rounds. The current adapter tests run without private files.
