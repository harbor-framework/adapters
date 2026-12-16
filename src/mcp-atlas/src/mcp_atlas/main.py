"""Generate Harbor tasks from MCP Atlas data."""

import argparse
from pathlib import Path

from .adapter import MCPAtlasAdapter

DEFAULT_OUTPUT_DIR = Path("datasets/mcp-atlas")

# Fixed sample from the measured upstream and Harbor parity runs.
PARITY_TASK_IDS = (
    "688706e2ca6b330849710721",
    "688ba1b3e95696e72dd93e8e",
    "688ba1b3e95696e72dd93eaf",
    "688fb11183792b921381bd14",
    "6890e7fd2516f66b0a628e68",
    "6896416f7b30e5d8ccd7c8b4",
    "6896416f7b30e5d8ccd7c8bf",
    "6896416f7b30e5d8ccd7c8c6",
    "6897a6002b64a8c831efa2fb",
    "6897a6002b64a8c831efa301",
    "68993ef3cf3e953b8ab83f88",
    "68993ef3cf3e953b8ab83fa9",
    "68993ef3cf3e953b8ab83fdf",
    "689cd6f8522029b7ad7b2026",
    "689f4d693e212e8ef3390731",
    "689f4d693e212e8ef339073e",
    "689f4d693e212e8ef3390740",
    "68a398aa2f58036e8d45edd2",
    "68a398aa2f58036e8d45ede2",
    "68a398aa2f58036e8d45ede3",
    "68a398aa2f58036e8d45ee01",
    "68a398aa2f58036e8d45ee09",
    "68a398aa2f58036e8d45ee0c",
    "68a398aa2f58036e8d45ee11",
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write generated tasks",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Generate only the first N tasks",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing tasks",
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these task IDs",
    )
    selection.add_argument(
        "--split", choices=("full", "parity"), default="full",
        help="Generate the Oracle-verified tasks (full) or the frozen parity sample",
    )
    selection.add_argument(
        "--all-tasks", action="store_true",
        help="Generate all 500 public tasks. Tasks without a verified Oracle answer have no solution/.",
    )
    parser.add_argument("--require-oracle", action="store_true", help="Require an answer for every selected task")
    parser.add_argument(
        "--dataset", type=Path,
        help="Use a local MCP Atlas Parquet file instead of downloading the public dataset.",
    )
    parser.add_argument("--scorer", type=Path, required=True, help="Path to the upstream score_claims.py")
    parser.add_argument(
        "--agent-host", action="append",
        help="Restrict agent network access to these hosts (default: public). Repeat for each host.",
    )
    parser.add_argument("--judge-host", help="Restrict verifier egress to this host")
    parser.add_argument(
        "--public-agent-network", action="store_true",
        help="Give the agent unrestricted network access. This is the default; the flag overrides --agent-host.",
    )
    parser.add_argument(
        "--offline-agent", action="store_true",
        help="Generate tasks with no agent network access (enough for Oracle replay only).",
    )
    parser.add_argument(
        "--oracle-dir", type=Path,
        help="Directory of TASK_ID.txt Oracle answers (default: the bundled oracle-answers/)",
    )
    args = parser.parse_args()

    adapter = MCPAtlasAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=list(PARITY_TASK_IDS) if args.split == "parity" else args.task_ids,
        dataset=args.dataset,
        scorer=args.scorer,
        judge_host=args.judge_host,
        oracle_dir=args.oracle_dir,
        agent_hosts=args.agent_host,
        require_oracle=args.require_oracle,
        parity=args.split == "parity",
        all_tasks=args.all_tasks,
        public_agent_network=args.public_agent_network,
        offline_agent=args.offline_agent,
    )

    adapter.run()


if __name__ == "__main__":
    main()
