# Check an adapter before parity

A reviewer with write access can comment `/check-adapter-oracle` on an open PR that changes one adapter under `src/`. Check the generator, upstream pin, runtime and scoring rubric first. The workflow runs contributor code on a fresh GitHub-hosted runner. Only request it for public CPU tasks you have reviewed.

The reply links to the Actions run for the PR commit. If the adapter or dataset changes, post a new command. The comment trigger becomes available once the workflow is on the default branch.

## How do I connect an adapter?

You can collect scores without adding any CI settings to the adapter. For a standard adapter, CI runs `uv run --frozen <script> --output-dir /tasks` in a clean copy of its project. It uses the script named after the directory or the only entry in `[project.scripts]`. For locked projects without a console script, CI also recognizes a top-level `run_adapter.py` with a single `--output-dir` or `--task-dir` flag. Both paths need `uv.lock`. Generate one directory per task and keep run configs outside the export.

Link one public [dataset PR](https://github.com/harbor-framework/harbor-datasets/pulls) or a dataset tree at a full commit SHA in the PR description or adapter README. CI compares the entire export with `datasets/<adapter>`, excluding the registry's top-level `dataset.toml`. Missing or conflicting links leave the comparison pending.

For an optional automatic score check, use the adapter's `pyproject.toml` to declare the upstream commit the generator uses and the full-credit score from its rubric. For a binary task these two lines under the table heading are enough.

```toml
[tool.harbor.oracle]
upstream = "0123456789abcdef0123456789abcdef01234567"
expected = 1
```

If your generator needs a subcommand, the dataset has a different name, or the verifier reports a named score, you can use the same workflow. For example, suppose the reference answer should earn two points.

```toml
[tool.harbor.oracle]
upstream = "0123456789abcdef0123456789abcdef01234567"
command = "export-tasks"
args = ["generate", "--split", "test"]
dataset = "example-v2"
metric = "points"
expected = 2
```

Here CI runs `uv run --frozen export-tasks generate --split test --output-dir /tasks` and looks for `points` in the verifier rewards. If the CLI has a different interface, expose a project script that accepts `--output-dir`. The generator must pin its own inputs. Reviewers should verify the declared revision and score against upstream. CI cannot infer them from a successful run.

## What should I check in the summary?

- Compare the adapter and dataset commits with the PRs. Open `diff.json` in the `oracle-evidence` artifact to see missing, extra or changed files and task IDs.
- Read the selected count and scores. CI runs the latest stable Harbor CLI on all tasks up to 500. For larger exports it samples 500 distinct IDs using the adapter commit as the seed. `plan.json` records the selection and command.
- Open `tasks.md` or `scores.json` for individual results and logs. A reference answer that earns 1 out of 2 falls short. A timeout is unscored. A missing expectation needs review. A task that never started stays on the list.
- A green job means CI collected the scores and found no mismatch in the checks it could perform. If the upstream revision, expected score or dataset is missing, CI flags the decision for a reviewer. You can review the raw scores against upstream without asking the author to add settings. A known score mismatch, a file diff, an unscored task or an incomplete run fails the job. Try one to five tasks yourself before parity.

## What can run here?

The pilot supports standalone Docker tasks, including separate verifiers, with a single full-credit target and no credentials. For variable rubrics, omit `expected` and review scores individually. GPU tasks, paid judges, custom Compose services and tasks that need injected environment variables require a different runner or manual review. Large runs may hit the 85-minute trial limit. Inspect partial results before requesting another run.

The job that posts the run link only reads GitHub metadata and the README. The execution job has read-only repository access and no provider keys. The generator runs as an unprivileged container user. Harbor runs on the disposable VM with a clean environment. Treat exported files and logs as contributor-controlled. Use public data only. Artifacts expire after seven days.
