import argparse
from pathlib import Path

from .adapter import ControlArenaBigCodeBenchHonestAdapter


def main() -> None:
    cli = argparse.ArgumentParser(description="Generate honest tasks from the full BigCodeBench release")
    cli.add_argument("--output-dir", type=Path)
    cli.add_argument("--split", choices=["full", "parity"], default="full")
    cli.add_argument("--limit", type=int)
    cli.add_argument("--overwrite", action="store_true")
    cli.add_argument("--task-ids", nargs="+", help="Upstream IDs, local names or registry IDs")
    cli.add_argument("--source-parquet", type=Path, help="Use a local copy of the pinned public Parquet")
    try:
        args = cli.parse_args()
        args.output_dir = args.output_dir or Path("datasets") / ("control-arena-bigcodebench-honest" + ("-parity" if args.split == "parity" else ""))
        paths = ControlArenaBigCodeBenchHonestAdapter(**vars(args)).run()
    except ValueError as error:
        cli.error(str(error))
    for path in paths:
        print(path)


if __name__ == "__main__":
    main()
