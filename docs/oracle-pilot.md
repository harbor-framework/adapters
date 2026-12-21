# Check an adapter before parity

A reviewer with write access can comment `/check-adapter-oracle` on an open PR that changes one adapter under `src/`. Check the generator, upstream pin, runtime and scoring rubric first. The workflow runs contributor code on a fresh GitHub-hosted runner. Only request it for public CPU tasks you have reviewed.

The reply links to the Actions run for the PR commit. If the adapter or dataset changes, post a new command. The comment trigger becomes available once the workflow is on the default branch.

## How do I connect an adapter?

You can collect scores without adding new settings. The workflow checks the existing project in this order.

1. Use the console script named after the directory or the only project script. Otherwise, look for `run_adapter.py` or a package's `main.py` with one recognizable output flag.
2. Use the committed `uv.lock` when available. For a project without a lock, resolve dependencies inside the disposable container and log the lock digest. The summary asks a reviewer to check the environment.
3. For older scripts without a project file, try plain Python only when the generator and adapter import standard-library modules or the local adapter. If other dependencies are needed, stop and identify the missing environment.

A recognized entry point may still need specific arguments or data access. Keep run configs outside the export. Files such as `metric.py` at the dataset root are compared but never sampled as tasks.

## How does CI choose the dataset?

Link a public [dataset PR](https://github.com/harbor-framework/harbor-datasets/pulls) or a tree at a full SHA. CI checks the adapter README and PR description first. If neither has a link, it reads `dataset_pr` from `parity_experiment.json`, including links under the former `laude-institute` owner. It compares every task file except the registry's top-level `dataset.toml`.

When two to six links all point to merged PRs and the registry has a directory with the same name, CI pins the registry's current main commit as a baseline. Confirm that revision before accepting the result. If the links conflict or the folder is missing, the comparison stays pending. To select a specific dataset PR, a reviewer can comment `/check-adapter-oracle dataset=238`. This starts a new run.

### Optional help with ambiguous links

The suggestion job lists up to six candidate dataset PRs and excludes closed, unmerged submissions. A single remaining candidate needs no model. With two or more, maintainers can opt into one Anthropic Messages request per run by setting repository variables `ORACLE_HINT_ENABLED=true`, `ORACLE_HINT_MODEL` and a dedicated `ORACLE_HINT_KEY` secret. Set a spending limit with the provider. Leaving the feature off costs nothing.

The separate read-only job sends just the adapter name, candidate numbers and public PR titles. It checks out only trusted scripts. The request has a 15-second timeout, a 16-token output cap and no retries. Only an existing candidate number can appear as a suggestion. An error, abstention or invalid answer leaves the choice to the reviewer. A suggestion cannot run a command, select the actual comparison revision or change a score.

## How do I specify a score?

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
