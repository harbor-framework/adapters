import argparse
from pathlib import Path

from .adapter import OmegaUseOfficeValAdapter


def main():
    parser = argparse.ArgumentParser(description="Generate OmegaUse-OfficeVal tasks")
    parser.add_argument("--output-dir", type=Path, default=Path("datasets/omegause-officeval"))
    parser.add_argument(
        "--cache-dir", type=Path, default=Path.home() / ".cache/harbor-adapters/officeval"
    )
    parser.add_argument(
        "--source-dir", type=Path, help="Checkout of the pinned verifier repository"
    )
    parser.add_argument(
        "--data-dir", type=Path, help="Pinned Hugging Face snapshot, including tasks and task_files"
    )
    parser.add_argument(
        "--reference-dir", type=Path, help="Reference deliverables in officeval_NNN/ directories"
    )
    parser.add_argument("--language", choices=("zh", "en"), default="zh")
    parser.add_argument("--split", choices=("full", "static", "layout", "oracle"), default="full")
    parser.add_argument("--task-ids", nargs="+")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    OmegaUseOfficeValAdapter(parser.parse_args()).run()


if __name__ == "__main__":
    main()
