"""
Main entry point for the template adapter. Do not modify any of the existing flags.
You can add any additional flags you need.

Constructs the Adapter class defined in adapter.py and calls run() to generate tasks
in the Harbor format at the configured output directory.
"""

import argparse
from pathlib import Path

from .adapter import VisSearchBenchAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "vissearch-bench"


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
        help="Refuse existing tasks only when false. Existing task directories are preserved either way.",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these task IDs",
    )
    parser.add_argument(
        "--split",
        choices=("full", "parity"),
        default="full",
        help="Generate the full release or the deterministic parity sample",
    )
    parser.add_argument(
        "--data-path",
        type=Path,
        default=None,
        help="Use a local copy of the pinned upstream Parquet release",
    )
    parser.add_argument(
        "--agent-profile",
        choices=("direct", "react"),
        default="direct",
        help="Select the faithful five-tool ReAct task profile when preparing parity tasks",
    )
    args = parser.parse_args()

    adapter = VisSearchBenchAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        split=args.split,
        data_path=args.data_path,
        agent_profile=args.agent_profile,
    )

    adapter.run()


if __name__ == "__main__":
    main()
