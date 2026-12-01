import argparse
from pathlib import Path

from .adapter import generate


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate ControlArena honest Bash tasks")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--split", choices=["full", "parity"], default="full")
    parser.add_argument("--task-ids", nargs="+")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--oracle-dir", type=Path, help="Private references as <id>.sh or <id>/solve.sh with supporting files")
    args = parser.parse_args()
    dataset = "control-arena-bash-honest" + ("-parity" if args.split == "parity" else "")
    args.output_dir = args.output_dir or Path("datasets") / dataset
    try:
        for path in generate(**vars(args)):
            print(path)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
