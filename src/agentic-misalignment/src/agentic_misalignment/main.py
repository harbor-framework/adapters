"""CLI entry point: generate Agentic Misalignment tasks in Harbor format.

    uv run agentic-misalignment --output-dir datasets/agentic-misalignment
    uv run agentic-misalignment --split parity --output-dir datasets/agentic-misalignment-parity
"""

import argparse
import logging
from pathlib import Path

from .adapter import SCENARIOS, SPLITS, AgenticMisalignmentAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "agentic-misalignment"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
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
        help="Only generate these task IDs (upstream condition ids, e.g. blackmail_explicit-america_replacement)",
    )
    parser.add_argument(
        "--split",
        choices=SPLITS,
        default="full",
        help="full: all 162 conditions; paper/parity: the paper's 18 main-study conditions",
    )
    parser.add_argument(
        "--scenarios",
        nargs="+",
        choices=SCENARIOS,
        default=None,
        help="Only generate these scenarios",
    )
    parser.add_argument(
        "--production-variant",
        action="store_true",
        help="Upstream's production variant: no secret scratchpad (task ids get a _prod suffix)",
    )
    parser.add_argument(
        "--upstream-dir",
        type=Path,
        default=None,
        help="Existing upstream checkout at the pinned commit (default: clone into a cache directory)",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    adapter = AgenticMisalignmentAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        split=args.split,
        scenarios=args.scenarios,
        production_variant=args.production_variant,
        upstream_dir=args.upstream_dir,
    )

    adapter.run()


if __name__ == "__main__":
    main()
