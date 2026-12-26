Verifier hardening applied on top of the RSI-Exam 0.1 tasks. Each file here replaces the
file at the same path in the named task. The scoring formula, anchors, data and
instructions are not changed.

## qec_decoder_arena

`tests/grade.py` and `tests/Dockerfile` are copied unchanged from upstream's own fix in
RSI-Exam 1.0 (MIT License, (c) RSI-Exam Team):
https://huggingface.co/datasets/RSI-Exam/RSI-Exam-1.0/tree/9139a8a6076b5681debb95b75c30c665c4f09cd4/tasks/qec_decoder_arena/tests

- 0.1 runs the submission as root next to the sealed labels, so a submission can read
  `eval_truth.npz` and score 1.0.
- With the fix, the submission runs as `nobody` (uid 65534) in a private working copy,
  `/tests` is readable by root only, and the child's helper scripts live in `/opt/qec`.
- Not taken from 1.0: `tests/anchors.json` (1.0 changes the SOTA anchor, which would
  change scores) and `tests/test.sh` (1.0 also changes how a grader crash is reported).
