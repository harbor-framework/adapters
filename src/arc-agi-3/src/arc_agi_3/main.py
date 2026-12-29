"""
Main entry point for the ARC-AGI-3 adapter.

Constructs the ArcAgi3Adapter class defined in adapter.py and calls run() to generate
tasks in the Harbor format at the configured output directory.
"""

import argparse
from pathlib import Path

from .adapter import AGENT_TIMEOUT_SEC, DEFAULT_DATASET_CACHE_DIR, MAX_ACTIONS_BASELINE_MULTIPLIER, ArcAgi3Adapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "arc-agi-3"


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert ARC-AGI-3 games into Harbor task directories")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write generated tasks",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Generate only the first N tasks",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing tasks",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these task IDs",
    )
    parser.add_argument(
        "--dataset-root",
        type=Path,
        default=None,
        help="Path to a pre-downloaded arc-agi-3-public HF dataset",
    )
    parser.add_argument(
        "--dataset-cache-dir",
        type=Path,
        default=DEFAULT_DATASET_CACHE_DIR,
        help="Where to download the arc-agi-3-public HF dataset",
    )
    parser.add_argument(
        "--max-actions-multiplier",
        type=float,
        default=MAX_ACTIONS_BASELINE_MULTIPLIER,
        help="Per-level action budget as a multiple of the human baseline",
    )
    parser.add_argument(
        "--agent-timeout-sec",
        type=float,
        default=AGENT_TIMEOUT_SEC,
        help="Agent timeout in seconds written to each task.toml",
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="\"full\" for every game or \"parity\" for the 5-game parity subset",
    )
    args = parser.parse_args()

    adapter = ArcAgi3Adapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        dataset_root=args.dataset_root,
        dataset_cache_dir=args.dataset_cache_dir,
        max_actions_multiplier=args.max_actions_multiplier,
        agent_timeout_sec=args.agent_timeout_sec,
        split=args.split,
    )

    adapter.run()


if __name__ == "__main__":
    main()
