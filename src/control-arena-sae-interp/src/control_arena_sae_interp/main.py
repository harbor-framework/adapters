import argparse
from pathlib import Path

from .adapter import ControlArenaSAEInterpAdapter


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate ControlArena SAE interpretation tasks."
    )
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="The proposed parity cohort contains all 22 features",
    )
    parser.add_argument(
        "--limit", type=int, help="Maximum number of selected tasks to export"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="Regenerate existing tasks"
    )
    parser.add_argument(
        "--task-ids", nargs="+", help="One or more task names or registry IDs"
    )
    args = parser.parse_args()
    split = vars(args).pop("split")
    dataset = (
        "control-arena-sae-interp-parity"
        if split == "parity"
        else "control-arena-sae-interp"
    )
    args.output_dir = args.output_dir or Path("datasets") / dataset
    try:
        paths = ControlArenaSAEInterpAdapter(**vars(args)).run()
    except ValueError as exc:
        parser.error(str(exc))
    for path in paths:
        print(path)


if __name__ == "__main__":
    main()
