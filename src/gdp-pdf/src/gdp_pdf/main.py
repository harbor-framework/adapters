"""Command-line entry point: `uv run gdp-pdf --output-dir <path>`."""

import argparse
import logging
from pathlib import Path

from .adapter import GdpPdfAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "gdp-pdf"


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
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these tasks (Harbor names like hr-03, or upstream task ids)",
    )
    parser.add_argument(
        "--oracle-dir",
        type=Path,
        default=None,
        help="Oracle answers: the published dataset dir (<task>/solution/answer.md), or files named "
        "<task>.md or <upstream task_id>.md (as scripts/build_oracle.py writes them)",
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="full: all 99 tasks; parity: the 30-task parity subset (3 per domain, seed 0)",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    adapter = GdpPdfAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        oracle_dir=args.oracle_dir,
        split=args.split,
    )

    adapter.run()


if __name__ == "__main__":
    main()
