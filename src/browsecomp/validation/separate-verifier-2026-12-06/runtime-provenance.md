# BrowseComp separate-verifier runtime validation — 2026-12-06

Task `browsecomp/browsecomp_001`, real source row 0, was materialized privately from the current public scaffold. Harbor 0.28.0 (release commit `5e117052dfa4a6262c93fc5d5655473b0ce38969`) ran two sequential oracle utility trials on local Docker 29.0.1, Linux arm64.

| Submission | Observed reward | Runtime exception | Grading path |
| --- | --- | --- | --- |
| Reference answer | 1.0 | None | Existing normalized exact match |
| Deliberately wrong answer | 0.0 | None | Existing strict fallback, with credentials absent |

Both collected `/app/answer.txt` successfully and the saved artifact bytes matched their intended submission. Docker lifecycle events identify separate agent/verifier containers for each trial and show each agent container destroyed before its verifier started. The verifier therefore graded transferred artifacts in a new sandbox.

No browsing model, solver parity, or LLM judge call ran. This is representative runtime isolation/output-transfer evidence; it does not establish the LLM judge branch, full-benchmark oracle coverage, or parity.

The first setup failed because an obsolete Compose wrapper referenced removed Harbor log-mount variables. That source compatibility issue was fixed by removing the wrapper. A second setup then failed because the local Docker daemon's predefined address pools were exhausted. The successful validation added minimal `services.main.network_mode: bridge` Compose overlays only to private fixture copies of both environments, using the existing public bridge without changing daemon settings or pruning unrelated networks. This host workaround is not part of the production adapter.

`runtime-summary.json` and `runtime-lifecycle.json` contain sanitized observed results. `runtime-source-code-checksums.json` records the source tree used for correlation with the eventual follow-up commit. Full private tasks, submitted bytes, manifests, grader stdout, command records and earlier failures remain outside the repository and must not be published because they contain protected benchmark content.
