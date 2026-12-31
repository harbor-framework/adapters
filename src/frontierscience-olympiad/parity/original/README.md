# Inspect reference arm

Adapted from the [MIT-licensed Claude Code integration](https://github.com/sakura657/inspect_evals/tree/29cd2c6/src/inspect_evals/frontierscience/parity). The local `../task.py` supplies the pinned Olympiad dataset, independent sample IDs and binary scoring. This is not the Research rubric. The execution image preinstalls the pinned CLI. The solver checks the installed version before attempting installation.

From the adapter root, follow [PARITY.md](../../PARITY.md) to build images and configure the two endpoints. Run `parity/run.sh full prepare` followed by `parity/run.sh full inspect 1`. The solver reads `FSO_SOURCE` directly; generated Harbor tasks are checked by the runner but do not supply Inspect answers. The scorer grades only `/workspace/answer.md`. Compare with `parity/run.sh full harbor 1` and `python parity/report.py "$FSO_RUNS" full 1`. Repeat with indices 2 and 3, then use `python parity/report.py "$FSO_RUNS" full 3`.
