"""Generate Harbor tasks for the original TaxCalcBench TY2024 release."""

import argparse
from pathlib import Path

from .adapter import TaxCalcBenchTY2024Adapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = (
    Path(__file__).resolve().parents[4] / "datasets" / "taxcalcbench-ty24"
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
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these task IDs",
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        help="Local TaxCalcBench Git repository containing the pinned commit",
    )
    args = parser.parse_args()

    adapter = TaxCalcBenchTY2024Adapter(
        args.output_dir,
        overwrite=args.overwrite,
        source_dir=args.source_dir,
        limit=args.limit,
        task_ids=args.task_ids,
    )

    adapter.run()


if __name__ == "__main__":
    main()
