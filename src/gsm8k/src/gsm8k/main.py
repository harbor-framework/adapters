"""Build GSM8K for the Harbor adapter CLI."""

import argparse
from pathlib import Path

from .adapter import Gsm8kAdapter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--split", choices=("test", "train", "parity"), default="test")
    parser.add_argument("--source", type=Path, help="Local copy of the pinned upstream JSONL")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--task-ids", nargs="+", default=[])
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    task_ids = [task for value in args.task_ids for task in value.split(",")]
    default = "gsm8k-train" if args.split == "train" else "gsm8k-test"
    adapter = Gsm8kAdapter(
        output=args.output_dir or Path("datasets") / default, selection=args.split,
        source=args.source, task_ids=tuple(task_ids), limit=args.limit, overwrite=args.overwrite,
    )
    manifest = adapter.run()
    print(f"Generated {manifest['task_count']} {args.split} tasks in {adapter.output}")


if __name__ == "__main__":
    main()
