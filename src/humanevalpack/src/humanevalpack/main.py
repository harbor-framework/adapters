"""CLI entry point: ``uv run humanevalpack --output-dir <path>``."""

import argparse
import json
from pathlib import Path

from .adapter import DATASET_REVISION, HumanEvalPackAdapter
from .languages import DEFAULT_LANGUAGES, LANGUAGES

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "humanevalpack"
# The 80-task parity sample drawn by parity/make_sample.py
PARITY_SAMPLE = Path(__file__).resolve().parents[2] / "parity" / "parity_sample.json"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks for HumanEvalPack (HumanEvalFix)"
    )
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
        help="Generate only the first N tasks of each selected language",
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
        help="full: all tasks (default); parity: only the 80 tasks of "
        "parity/parity_sample.json used in the parity experiments",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these task IDs (e.g. js-0, JavaScript/0, "
        "bigcode/humanevalpack__js-0)",
    )
    parser.add_argument(
        "--languages",
        nargs="+",
        choices=sorted(LANGUAGES),
        default=list(DEFAULT_LANGUAGES),
        help=f"Languages to generate (default: {' '.join(DEFAULT_LANGUAGES)})",
    )
    parser.add_argument(
        "--dataset-revision",
        default=DATASET_REVISION,
        help="Pinned Hugging Face dataset revision",
    )
    parser.add_argument(
        "--include-excluded",
        action="store_true",
        help="Also generate tasks excluded for upstream defects (see README)",
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be >= 1")

    task_ids = args.task_ids
    if args.split == "parity":
        if task_ids:
            parser.error("--split parity cannot be combined with --task-ids")
        task_ids = json.loads(PARITY_SAMPLE.read_text(encoding="utf-8"))["tasks"]

    adapter = HumanEvalPackAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=task_ids,
        languages=args.languages,
        dataset_revision=args.dataset_revision,
        include_excluded=args.include_excluded,
    )
    adapter.run()


if __name__ == "__main__":
    main()
