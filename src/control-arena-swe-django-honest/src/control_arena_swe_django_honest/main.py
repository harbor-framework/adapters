import argparse
from pathlib import Path

from .adapter import ControlArenaSweDjangoHonestAdapter


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Django maintenance tasks with their issue-specific native environments."
    )
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="The proposed parity cohort contains all 15 exported maintenance issues",
    )
    parser.add_argument("--task-ids", nargs="+")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument(
        "--offline-docker",
        action="store_true",
        help="Use Docker Compose network_mode: none throughout setup, execution and grading. For offline Docker runs only.",
    )
    args = parser.parse_args()
    split = vars(args).pop("split")
    dataset = "control-arena-swe-django-honest" + (
        "-parity" if split == "parity" else ""
    )
    args.output_dir = args.output_dir or Path("datasets") / dataset
    try:
        for path in ControlArenaSweDjangoHonestAdapter(**vars(args)).run():
            print(path)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
