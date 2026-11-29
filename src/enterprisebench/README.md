# DevRev Enterprise-Bench v1 CRM reference solutions

## Overview

This adapter adds executable reference solutions to three native Harbor tasks in DevRev's original 14-task L1–L2 release. It copies the published task files byte for byte and adds only the solution directory. Use the 14-task v1 package. The 42-task Enterprise-Bench 2.0 release uses different data and interfaces. [Original Harbor Hub dataset](https://hub.harborframework.com/datasets/Enterprise-Bench/l1-l2-bench)

## What is Enterprise-Bench?

DevRev evaluates enterprise agents on a synthetic payments company's engineering, sales, and support workflows. The reference solutions here use the v1 CRM tool to query accounts, users, opportunities, and cases. [Upstream repository at the v1 revision](https://github.com/devrev/enterprise-bench/tree/6220f818b0cf678471168d2c626a12fcce24ccf6)

## Adapter Features

| Task | Reference solution |
|---|---|
| `eng-l1-b` | Counts all historical tickets and open or in-progress tickets per account, including accounts with zero open tickets. |
| `sales-l1-a` | Resolves Marcus Webb and his active opportunities, then ranks their accounts by unresolved ticket count. |
| `support-l1-a` | Searches the subjects of unresolved tickets for “refund” and ranks the matching accounts, with ticket IDs and subjects. |

Each solution queries the original CRM MCP server and submits one answer to the task's HTTP endpoint. Solutions run independently and require no access to grading criteria, reference answers, fixture files, or a model. The upstream verifier requires a judge credential.

## Generated Task Structure

Each task retains the original `task.toml`, `instruction.md`, `README.md`, Dockerfile, and complete `tests/` directory. The adapter copies `solution/solve.sh`, a task-specific Python entry point, and the CRM client into each task. The input digest must match the published v1 task.

## Run Evaluation / Harness

The original 14 tasks are published under `Enterprise-Bench/l1-l2-bench`. The new reference solutions run from a generated local path. Prepare the v1 conversational base image and start the v1 services using the pinned upstream checkout. With Docker running and the original verifier credential configured, run from the adapter checkout directory:

```sh
harbor run -c run_enterprisebench.yaml
```

The default addresses are the release's CRM MCP endpoint at `http://host.docker.internal:8012/mcp` and the in-task submission endpoint at `http://localhost:8000/submit_agent_response`. Docker Desktop supplies the host alias. Follow the upstream build and service instructions for the shared infrastructure. [DevRev v1 runbook](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/SKILL.md)

## Usage: Create Task Directories

Run these commands from `src/enterprisebench`. Keep the capitalization of the published package name.

```sh
harbor download Enterprise-Bench/l1-l2-bench --export -o registry
uv run enterprisebench --source-dir registry/l1-l2-bench --output-dir datasets/enterprisebench
```

Use `--task-ids eng-l1-b` to select specific tasks, `--limit N` to limit the selection, and `--overwrite` to refresh existing output. The generated dataset uses the original infrastructure archives from the export. Standalone task folders do not embed those shared services.

## Comparison with Original Benchmark (Parity)

Model parity and formal containerized oracle scores are pending. `parity_experiment.json` contains no experimental results.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|---|---|---|---:|---|---|---|
| Pending | Pending | Upstream judge pass rate | 0 | 3 adapted tasks | — | — |

The loopback smoke test runs the released CRM and submission applications locally. Each of the three reference solutions submitted exactly once. An independent calculation over the original CRM tables matched every submitted row in order: 42 accounts for `eng-l1-b`, five for `sales-l1-a`, and two for `support-l1-a`. The MCP 1.21.2 test server logged a stream-close exception at disconnect after it returned the query results. Both services shut down and all three checks exited successfully. To reproduce:

```sh
for id in eng-l1-b sales-l1-a support-l1-a; do
  uv run --no-project --python 3.12 --with mcp==1.21.2 --with fastmcp==2.13.1 --with fastapi==0.114.1 --with uvicorn==0.55.0 python tests/smoke_crm.py --bundle registry/l1-l2-bench --tasks datasets/enterprisebench --task-id "$id" || exit 1
done
```

## Notes & Caveats

The upstream sales rubric and reference trajectory identify the owner of TechFlow Payments Inc (`ACC-001`) as `USER-001`. The published v1 CRM fixture assigns the account to `USER-032`, Marcus Webb. An answer faithful to the fixture may lose judge credit on this criterion. The adapter preserves the upstream rubric and derives its answer from the CRM response. The other eleven v1 tasks are outside this initial CRM subset. [Upstream criterion](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/sales-l1-a/tests/criteria.yaml)

## Installation / Prerequisites

Use Python 3.12, uv, and Harbor. Source package resolution was checked with Harbor 0.27.0. The generator uses only the Python standard library. Docker and the original DevRev service stack are needed for a Harbor trial. The smoke test needs only Python dependencies and localhost connectivity.

## Troubleshooting

A digest mismatch indicates the selected task is different from the published v1 Hub package. Download the exact package shown above into a fresh source directory. For CRM connection errors in a trial, check that the v1 CRM service is accessible from the task container.

## Citation

```bibtex
@misc{enterprise-bench-2026,
  title = {Enterprise-Bench: An Open Benchmark for Enterprise AI Agents},
  author = {Smith, Jeff and {DevRev Office of the CTO}},
  year = {2026},
  url = {https://hub.harborframework.com/datasets/Enterprise-Bench/l1-l2-bench}
}
```

## Authors & Contributions

DevRev authored the benchmark, released data, and judge. Yifan Xu contributed the reference-solution adapter and fixture-based checks.
