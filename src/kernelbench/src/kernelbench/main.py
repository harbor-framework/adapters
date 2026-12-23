"""
Main entry point for the template adapter. Do not modify any of the existing flags.
You can add any additional flags you need.

Constructs the Adapter class defined in adapter.py and calls run() to generate tasks
in the Harbor format at the configured output directory.
"""

import argparse
from pathlib import Path

from .adapter import SPLITS, VARIANTS, KernelBenchAdapter

# Default output dir: <repo>/datasets/<variant>
DATASETS_DIR = Path(__file__).resolve().parents[4] / "datasets"


def _default_output_dir(variant: str, split: str) -> Path:
    name = f"{variant}-parity" if split == "parity" else variant
    return DATASETS_DIR / name


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help=(
            "Directory to write generated tasks "
            "(default: <repo>/datasets/<variant>, or <repo>/datasets/<variant>-parity for --split parity)"
        ),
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
        help=(
            "Only generate these task IDs or full task directory slugs, "
            "e.g. kernelbench-l1-019 or kernelbench-l1-019-relu"
        ),
    )
    parser.add_argument(
        "--variant",
        choices=VARIANTS,
        default="kernelbench",
        help="kernelbench (original grader) or kernelbench-verified (KBV grader)",
    )
    parser.add_argument(
        "--split",
        choices=SPLITS,
        default="full",
        help="full (all 249/246 tasks) or parity (fixed 30-task stratified subset: 12 L1 / 12 L2 / 6 L3)",
    )
    parser.add_argument(
        "--levels", type=int, nargs="+", choices=[1, 2, 3], default=[1, 2, 3]
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="Where the pinned upstream repos are checked out (default: ~/.cache/harbor-kernelbench)",
    )
    args = parser.parse_args()

    adapter = KernelBenchAdapter(
        args.output_dir or _default_output_dir(args.variant, args.split),
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        variant=args.variant,
        split=args.split,
        levels=args.levels,
        source_dir=args.source_dir,
    )

    adapter.run()


if __name__ == "__main__":
    main()
