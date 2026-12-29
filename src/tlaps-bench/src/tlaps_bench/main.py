"""Command line interface for generating TLAPS-Bench tasks."""

import argparse
import subprocess
from pathlib import Path

from .adapter import SPLITS, TLAPSBenchAdapter


def default_output_dir(split: str | None) -> Path:
    # Source checkouts use the adapters repository root. A wheel installation
    # should never put generated data inside its Python environment.
    project = Path(__file__).resolve().parents[2]
    root = Path.cwd()
    if project.parent.name == "src" and (project / "pyproject.toml").is_file():
        root = project.parents[1]
    suffix = f"-{split}" if split and split != "current" else ""
    return root / "datasets" / f"tlaps-bench{suffix}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Task directory (default: datasets/tlaps-bench, with a suffix for other splits or explicit selections)",
    )
    parser.add_argument(
        "--limit", type=int, help="Take the first N selected modules in benchmark order"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="Replace existing selected tasks"
    )
    parser.add_argument(
        "--task-ids", nargs="+", help="Upstream specification IDs or Harbor task names"
    )
    parser.add_argument(
        "--split", choices=SPLITS, help="Default: current, or all for explicit task IDs"
    )
    parser.add_argument(
        "--list",
        action="store_true",
        dest="list_only",
        help="List tasks and reference availability without writing",
    )
    parser.add_argument(
        "--repo-path",
        type=Path,
        help="Local TLAPS-Bench git repository containing the pinned revision",
    )
    parser.add_argument(
        "--oracle-dir",
        type=Path,
        help="Local reference modules or TLAPS-Bench run directory",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--no-oracles",
        action="store_true",
        help="Omit solutions and skip public proof downloads",
    )
    group.add_argument(
        "--require-oracles",
        action="store_true",
        help="Fail if any selected module lacks a reference",
    )
    parser.add_argument(
        "--check-timeout",
        type=int,
        default=600,
        help="Base proof-check budget in seconds, before upstream scaling",
    )
    try:
        args = parser.parse_args()
        if args.output_dir is None:
            selection = "selected" if args.task_ids else args.split
            args.output_dir = default_output_dir(selection)
        TLAPSBenchAdapter(**vars(args)).run()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
