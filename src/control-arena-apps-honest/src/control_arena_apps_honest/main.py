import argparse
from pathlib import Path

from .adapter import generate


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate honest tasks from the complete pinned APPS release.")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--split", choices=["full", "parity"], default="full")
    parser.add_argument("--task-ids", nargs="+", help="Task names or control-arena/ registry IDs")
    parser.add_argument("--limit", type=int, help="Maximum number of selected tasks")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing generated tasks")
    parser.add_argument("--cohort", choices=["all", "native-default"], default="all",
                        help="All scoreable tasks or the native working-reference/determinism filters")
    parser.add_argument("--report", type=Path, help="Write a JSON account of generated and excluded source IDs")
    parser.add_argument("--source-dir", type=Path, help="Directory containing the pinned upstream Parquet shards")
    args = parser.parse_args()
    args.output_dir = args.output_dir or Path("datasets") / ("control-arena-apps-honest" + ("-parity" if args.split == "parity" else ""))
    try:
        for path in generate(**vars(args)):
            print(path)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
