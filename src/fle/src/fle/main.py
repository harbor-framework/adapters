"""Command line task generation."""

import argparse
from pathlib import Path

from fle.adapter import FleAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate all 24 FLE throughput tasks")
    parser.add_argument("--output-dir", type=Path, default=Path("datasets/fle"))
    parser.add_argument("--source-dir", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--task-ids", nargs="+")
    parser.add_argument(
        "--network-profile",
        choices=("harbor", "docker-offline"),
        default="harbor",
        help="Use Harbor egress policies or static Docker isolation for host-driven agents",
    )
    targets = parser.add_mutually_exclusive_group()
    targets.add_argument(
        "--quota", type=int, help="Positive absolute throughput target"
    )
    targets.add_argument(
        "--quota-multiplier",
        type=float,
        help="Positive scale of each upstream target, rounded up to an integer",
    )
    parser.add_argument(
        "--oracle-dir",
        type=Path,
        help="Directory of independently validated <upstream_task_key>.py programs",
    )
    args = parser.parse_args()
    paths = FleAdapter(**vars(args)).run()
    print(f"Generated {len(paths)} tasks in {args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
