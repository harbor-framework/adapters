# Coding verifier review

The [Gemma 4 Developer Agent writeup on Kaggle](https://www.kaggle.com/competitions/gemma-4-developer-agent/writeups/by-yurnero-alehandreus-conor) describes two ways to get credit without solving a task. A submission can influence the runner's pass records or tailor its behavior to the active assertion. Both can occur outside Python.

**Source checks are advisory.** “Screen” in the table means the [shared script](../scripts/check_swe_patch.sh) warns on stderr about patterns such as test identity lookups, runner hooks or unconditional equality. Matches and scan errors leave the reward unchanged. For repository tasks the script compares against the supplied base revision. FeatureBench, SWE-Lancer and SWE-smith use the working tree relative to HEAD, which can miss committed changes.

**Result checks affect the reward.** For example, the [pytest wrapper](../scripts/run_checked_pytest.py) requires a successful exit and a fresh report with a passing test. Where a specific test determines correctness, the wrapper can require its name.

## Adapter coverage

| Adapter | Finding and action |
| --- | --- |
| swebench, featbench | Screen changes against the base commit. Reject patch application errors, aborted pytest runs, unexpected log delimiters and empty parsed results. |
| swebench_multilingual | Screen the repository. Allow a single ordered upstream output section and reject ambiguous delimiters or empty results. |
| swebenchpro | Screen changes and require fresh parser output. Check required names and reject contradictory results. |
| multi-swe-bench | Screen changes and reject missing commands, terminated runners, empty passes and contradictory required results. |
| swegym | Screen repository changes and uploaded patches. Require evidence for each named test and reject conflicting results. |
| swesmith | Screen working tree changes, check runner status and clear inherited pytest options for grading. |
| swelancer | Screen coding tasks and extract grading tests into a clean directory. Manager tasks are outside this review. |
| aider_polyglot | Screen the workspace. Check for completed tests in Python, Go and Rust. Propagate C++ and JavaScript fallback failures. |
| algotune | Screen the solver before performance tests. Keep upstream speedup and minimum scores. |
| autocodebench | Screen submitted source before delegating to the sandbox package. The package determines execution outcomes. |
| bigcodebench_hard | Screen the solution, restrict names imported into the test module and require a fresh pytest report. |
| codepde | Screen the solver, require the accuracy test to pass and reject ambiguous evaluator scores. |
| cooperbench | Screen the merged patch before the image's feature tests. |
| crustbench | Screen Rust sources and require at least one passing Cargo test. |
| deveval | Require the final status appended by the wrapper. Success text earlier in a failing log no longer counts. |
| ds1000 | Screen the extracted snippet. Award credit only after the test program finishes. |
| evoeval | Screen the solution and require the correctness test to pass. File existence alone is insufficient. |
| featurebench | Screen working tree changes. Require a fresh report for direct pytest commands in both test phases. |
| gso | Screen the patch. An optimization flag cannot override a failed correctness check. |
| humanevalfix | Screen source files and execute the original assertions separately. Require completion even when the child exits with status zero. |
| livecodebench | Screen the solution, compare plain data and require completion of a nonempty test run. |
| quixbugs | Screen Python and Java, use a verifier copy of the Python original for the one-line check and require fresh pytest results. |
| research-code-bench | Screen the target file after insertion and require completed pytest results. Keep the weighted JSON reward. |
| scicode | Screen the solution and require each evaluated child to reach the end of its assertions. |
| swtbench | Screen the generated test patch and use the parser's written result. Ignore success text in its log. |
| usaco | Screen the solution and recognize the judge's success record. A wrong answer containing “passed” remains wrong. |
| abc-bench | Unchanged. The adapter translates external task scripts that exercise the backend over HTTP. |
| dacode | Unchanged. The verifier evaluates output artifacts in its own environment. |
| frontier-cs-algorithm | Unchanged. The judge sidecar scores C++ submissions. |
| programbench | Unchanged. Hidden tests run in a separate verifier sandbox after artifact handoff. |
| devopsgym | Monitor tasks now use the final pytest command's status. Other task families use separate upstream scripts. |
| qcircuitbench | Screen the selected solution before import and reset the reward if evaluation fails. |
| compilebench | Unchanged. The adapter copies upstream verifiers. Sampled scripts propagate pipeline failures. |
| rexbench | Unchanged. Sampled upstream graders compare numerical results to target ranges. |
| webgen_bench | Unchanged. Browser interactions are evaluated by WebVoyager. |

## Verification and limits

Run the offline regression tests from the repository root.

```sh
python3 -m unittest discover -s scripts/tests
```

This review covers adapter code and templates, with selected upstream script checks and local fixtures. It does not cover every upstream task, container image or external judge. An unchanged entry means the review did not establish an equivalent false pass in the adapter.

Source checks can flag legitimate test infrastructure and miss indirect or disguised behavior. A process with access to the grader can also influence its reports. Stronger isolation requires a trusted grader outside the submission's execution environment. Regenerate tasks to apply verifier changes.
