"""Generate PlanBench tasks from a documented, repaired upstream checkout."""

import argparse
from pathlib import Path

from .adapter import PlanBenchAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "planbench"


def main() -> None:
    parser = argparse.ArgumentParser()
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
    parser.add_argument('--source-dir', type=Path, required=True,
                        help='Pinned LLMs-Planning checkout containing plan-bench/')
    parser.add_argument('--split', choices=('full', 'parity'), default='full',
                        help='All source tasks or the deterministic stratified 10%% cohort')
    parser.add_argument('--optimal-costs', type=Path, help='Override the bundled verified optimal planner costs')
    args = parser.parse_args()

    adapter = PlanBenchAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        source_dir=args.source_dir,
        split=args.split,
        optimal_costs=args.optimal_costs,
    )

    adapter.run()


if __name__ == "__main__":
    main()
