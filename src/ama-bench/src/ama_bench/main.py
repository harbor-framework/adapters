"""Entry point for the AMA-Bench Harbor adapter."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .adapter import AMABenchAdapter

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "ama-bench"

# Union of the alfworld-10 and random-30 parity subsets (37 episodes).
PARITY_TASK_IDS = """
3 4 7 21 23 30 31 32 33 34 35 36 37 38 39 50 53 62 77 78 83 88 91 104 122
125 128 142 143 146 154 168 183 190 194 197 199
"""


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description="Generate Harbor tasks for AMA-Bench")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write generated tasks (defaults to datasets/ama-bench)",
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
        "--split",
        choices=["full", "parity"],
        default="full",
        help="Generate all tasks or only the parity subset (ignored with --task-ids)",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these task IDs (episode ids like '0' or local ids like 'ama-bench-0')",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=None,
        help="Override HuggingFace download cache directory",
    )
    args = parser.parse_args()

    task_ids = args.task_ids
    if task_ids is None and args.split == "parity":
        task_ids = PARITY_TASK_IDS.split()

    adapter = AMABenchAdapter(
        output_dir=args.output_dir,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=task_ids,
        cache_dir=args.cache_dir,
    )
    adapter.run()


if __name__ == "__main__":
    main()
