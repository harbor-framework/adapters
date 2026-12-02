import argparse
from pathlib import Path

from .adapter import SWEBenchScienceAdapter

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "swe-bench-science"


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Harbor tasks from SWE-bench Science")
    parser.add_argument(
        "--source-dir", type=Path, required=True, help="Directory containing the upstream snapshot"
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--limit", type=int, help="Generate at most this many selected tasks")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing task directories")
    parser.add_argument("--task-ids", nargs="+", help="Three-digit IDs from the upstream default selection")
    oracle = parser.add_mutually_exclusive_group()
    oracle.add_argument("--oracle-patch", type=Path, help="Local reference patch for one selected task")
    oracle.add_argument(
        "--oracle-patches-dir",
        type=Path,
        help="Local directory containing task_NNN/oracle.patch for every selected task",
    )
    args = parser.parse_args()

    adapter = SWEBenchScienceAdapter(
        source_dir=args.source_dir,
        output_dir=args.output_dir,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=args.task_ids,
        oracle_patch=args.oracle_patch,
        oracle_patches_dir=args.oracle_patches_dir,
    )
    try:
        adapter.run()
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
