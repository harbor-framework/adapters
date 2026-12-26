"""Generate Harbor tasks for the original TaxCalcBench TY2025 release."""

import argparse
from pathlib import Path

from .adapter import TaxCalcBenchTY2025Adapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = (
    Path(__file__).resolve().parents[4] / "datasets" / "taxcalcbench-ty25"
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
    parser.add_argument(
        "--hub-release",
        action="store_true",
        help="Reproduce the published 1.0.0 task metadata exactly",
    )
    args = parser.parse_args()

    adapter = TaxCalcBenchTY2025Adapter(
        args.output_dir,
        overwrite=args.overwrite,
        source_dir=args.source_dir,
        hub_release=args.hub_release,
        limit=args.limit,
        task_ids=args.task_ids,
    )

    adapter.run()


if __name__ == "__main__":
    main()
