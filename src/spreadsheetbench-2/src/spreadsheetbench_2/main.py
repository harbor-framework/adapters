import argparse
from pathlib import Path

from .adapter import SpreadsheetBench2Adapter


def main():
    parser = argparse.ArgumentParser(description="Generate SpreadsheetBench 2 tasks")
    parser.add_argument("--output-dir", type=Path, default=Path("datasets/spreadsheetbench-2"))
    parser.add_argument(
        "--cache-dir", type=Path, default=Path.home() / ".cache/harbor-adapters/ssb2"
    )
    parser.add_argument("--source-dir", type=Path, help="Local checkout at the pinned Git revision")
    parser.add_argument("--data-dir", type=Path, help="Extracted spreadsheetbench-v2 directory")
    parser.add_argument(
        "--visual-reference-dir", type=Path,
        help="Optional task directories containing a reference answer.xlsx or answer.png for oracle runs",
    )
    parser.add_argument("--split", choices=("full", "numeric", "visual"), default="full")
    parser.add_argument("--task-ids", nargs="+")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    SpreadsheetBench2Adapter(parser.parse_args()).run()


if __name__ == "__main__":
    main()
