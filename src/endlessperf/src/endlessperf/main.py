import argparse
from pathlib import Path

from .adapter import EndlessPerfAdapter


def main():
    parser = argparse.ArgumentParser(description="Generate EndlessPerf 1.0 tasks")
    parser.add_argument("--output-dir", type=Path, default=Path("datasets/endlessperf"))
    parser.add_argument(
        "--source", type=Path, help="Local Git repository containing the release"
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--task-ids", nargs="+")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit must be positive")
    EndlessPerfAdapter(**vars(args)).run()


if __name__ == "__main__":
    main()
