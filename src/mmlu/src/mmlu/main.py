"""Command line entry points for the MMLU adapter."""

import argparse
from pathlib import Path
import sys

from .adapter import DEFAULT_IMAGE, LETTERS, build

CASES = (*LETTERS, "oracle", "empty", "multiple")

RUNS = Path("runs")
PARITY_IDS = Path(__file__).with_name("parity-ids.txt")


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("build", help="Generate tasks without running a model")
    generate.add_argument("--source", type=Path)
    generate.add_argument("--image", default=DEFAULT_IMAGE, help="Task image pinned by digest")
    generate.add_argument("--output-dir", type=Path, default=RUNS / "mmlu-test")
    generate.add_argument("--split", choices=("test", "parity"), default="test")
    generate.add_argument("--overwrite", action="store_true")
    select = generate.add_mutually_exclusive_group()
    select.add_argument("--coverage", action="store_true", help="One test record per subject")
    select.add_argument("--limit", type=int)
    select.add_argument("--task-ids", nargs="+")
    verify = commands.add_parser("accept", help="Run model-free native Harbor controls")
    verify.add_argument("--source", type=Path, help="Optionally recheck the CSV files against the manifest")
    verify.add_argument("--build-dir", type=Path, required=True)
    verify.add_argument("--work", type=Path, required=True)
    verify.add_argument("--provider", choices=("podman", "docker"), default="podman")
    verify.add_argument("--concurrency", type=int, choices=range(1, 5), default=1)
    verify.add_argument("--cases", choices=CASES, nargs="+", default=CASES)
    verify.add_argument("--shard-size", type=int, choices=range(1, 129), metavar="1–128", default=64)
    verify.add_argument("--task-ids", nargs="+")
    return parser


def main():
    options = sys.argv[1:]
    if options and options[0].startswith("--") and options[0] != "--help":
        options = ["build", *options]
    parser = cli()
    args = parser.parse_args(options)
    if args.task_ids:
        args.task_ids = [item.strip().removeprefix("mmlu/") for group in args.task_ids for item in group.split(",")]
        if not all(args.task_ids):
            parser.error("Empty task ID")
    if args.command == "build":
        if args.limit is not None and args.limit < 1:
            parser.error("--limit must be positive")
        if args.split == "parity" and args.task_ids is None:
            if args.coverage:
                parser.error("--split parity uses the frozen task IDs or an explicit --task-ids list")
            args.task_ids = PARITY_IDS.read_text(encoding="utf-8").splitlines()
        result = build(args.source, args.output_dir.absolute(), limit=args.limit, task_ids=args.task_ids,
                       coverage=args.coverage, image=args.image, selection=args.split, overwrite=args.overwrite)
        print(f'{result["task_count"]} tasks across {result["subject_count"]} subjects: {args.output_dir.resolve()}')
    elif args.command == "accept":
        from .acceptance import run
        run(args.source, args.build_dir.resolve(), args.work.resolve(), provider=args.provider,
            concurrency=args.concurrency, cases=tuple(dict.fromkeys(args.cases)), shard_size=args.shard_size,
            task_ids=args.task_ids)


if __name__ == "__main__":
    main()
