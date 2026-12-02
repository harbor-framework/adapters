"""Generate Harbor tasks from MCP Atlas data."""

import argparse
from pathlib import Path

from .adapter import MCPAtlasAdapter

DEFAULT_OUTPUT_DIR = Path("datasets/mcp-atlas")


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
    selection.add_argument("--split", choices=("full",), help="Generate the full public release (the default)")
    parser.add_argument("--require-oracle", action="store_true", help="Require an answer for every selected task")
    parser.add_argument(
        "--dataset", type=Path,
        help="Use a local MCP Atlas Parquet file instead of downloading the public dataset.",
    )
    parser.add_argument("--scorer", type=Path, required=True, help="Path to the upstream score_claims.py")
    parser.add_argument(
        "--agent-host", action="append",
        help="Allow an outbound host during setup and agent execution. Repeat for each host.",
    )
    parser.add_argument("--judge-host", help="Restrict verifier egress to this host")
    parser.add_argument("--oracle-dir", type=Path, help="Optional directory of TASK_ID.txt reference answers")
    args = parser.parse_args()

    adapter = MCPAtlasAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        dataset=args.dataset,
        scorer=args.scorer,
        judge_host=args.judge_host,
        oracle_dir=args.oracle_dir,
        agent_hosts=args.agent_host,
        require_oracle=args.require_oracle,
    )

    adapter.run()


if __name__ == "__main__":
    main()
