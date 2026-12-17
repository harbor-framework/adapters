"""CLI entry point for the OpenAI BrowseComp adapter."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from collections.abc import Sequence

from .adapter import BrowseCompAdapter

DEFAULT_OUTPUT_DIR = Path("datasets/browsecomp")

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Export BrowseComp registry scaffolds. Use browsecomp run to launch a job."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory for generated tasks (default: datasets/browsecomp)",
    )
    parser.add_argument(
        "--dataset-path",
        type=Path,
        default=None,
        help="Offline copy of the official CSV (the pinned checksum is enforced)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Generate the first N records (Harbor adapter convenience flag)",
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--examples",
        type=int,
        default=None,
        help="Match official --examples N sampling with random seed 0",
    )
    selection.add_argument(
        "--split",
        choices=["parity"],
        help="Generate the recorded seed-0 30-task parity subset",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace existing generated task directories",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Generate selected IDs (for example, 1 or browsecomp-0001)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["run"]:
        from .runtime import main as run

        return run(arguments[1:])
    args = build_parser().parse_args(arguments)

    logger.info("Generating BrowseComp registry scaffolds")
    adapter = BrowseCompAdapter(
        output_dir=args.output_dir,
        dataset_source=args.dataset_path,
        limit=args.limit,
        examples=30 if args.split == "parity" else args.examples,
        overwrite=args.overwrite,
        task_ids=args.task_ids,
    )
    task_paths = adapter.run()
    logger.info("Prepared %d tasks in %s", len(task_paths), args.output_dir.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
