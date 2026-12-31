import argparse
from pathlib import Path

from .adapter import FrontierScienceOlympiadAdapter


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--source", type=Path, help="Pinned olympiad/test.jsonl")
    parser.add_argument("--task-ids", nargs="+", help="Inspect IDs or generated names")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--prebuilt", action="store_true",
                        help="Use locally built parity images (see PARITY.md)")
    parser.add_argument("--overwrite", action="store_true")
    FrontierScienceOlympiadAdapter(**vars(parser.parse_args())).run()


if __name__ == "__main__":
    main()
