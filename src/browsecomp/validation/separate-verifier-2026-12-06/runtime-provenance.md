# Final BrowseComp verifier validation — 2026-12-06

Validated source commit: `fe5e0b1d3e37437cee89999acf56485aac6066dd`. All 13 source-file checksums in `runtime-source-code-checksums.json` were independently compared against Git blobs at this exact commit and matched. Fresh public scaffolds were generated through that source's adapter, and source row 0 of the checksum-verified official encrypted CSV was resolved privately through its `load_official_rows` and `prepare_task` functions.

Harbor **0.28.0**, release commit `5e117052dfa4a6262c93fc5d5655473b0ce38969`; local Docker **29.0.1**, Linux **arm64**. Task: `browsecomp/browsecomp_001`.

| Submission | Observed reward | Runtime exception | Grading path |
| --- | --- | --- | --- |
| Reference answer | 1.0 | None | Existing normalized exact match |
| Deliberately wrong utility submission | 0.0 | None | Existing strict fallback, credentials absent |

Both `/app/answer.txt` artifacts were collected successfully and their recorded bytes matched the intended submissions. Separate Docker agent/verifier projects were observed for both trials; each agent container was destroyed before its verifier container started. Prompts and grader logic were not changed in these private trial fixtures. Only the known-wrong utility solution differs from the reference solution.

This is real representative isolation/output-transfer evidence. No browsing solver or model judge call ran; it is neither full-dataset oracle evidence nor parity evidence, and it does not validate the LLM judge branch.

The Docker daemon's existing address pools were exhausted. Minimal `services.main.network_mode: bridge` Compose overlays were therefore added only to the private copies of both agent and verifier environments. This reuses the existing public bridge, preserves separate containers and artifact transfer, and changes neither daemon settings nor the production adapter. No unrelated Docker network was pruned. Earlier setup failures and the earlier pre-final-source successful check remain retained privately and are not substituted for this final-source check.

The public JSON files contain observed scores, lifecycle evidence, source checksums and source context. Full private task material, submission files, manifests, raw command/grader logs, Docker events and package versions remain outside the repository because they contain protected benchmark content.
