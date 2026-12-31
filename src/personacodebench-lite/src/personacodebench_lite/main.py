"""Command line entry point for the PersonaCodeBench Lite adapter."""

import argparse
import logging
import os
from pathlib import Path

from .adapter import PersonacodebenchLiteAdapter

DEFAULT_OUTPUT_DIR = (
    Path(__file__).resolve().parents[4] / "datasets" / "personacodebench-lite"
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate PersonaCodeBench Lite tasks in Harbor format"
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write generated tasks",
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="Generate only the first N tasks"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="Overwrite existing tasks"
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these tasks (upstream task IDs or generated names)",
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=os.environ.get("PCB_SOURCE"),
        help="PersonaCodeBench checkout or Parquet file. Defaults to $PCB_SOURCE, "
        "then to a verified download of the pinned release.",
    )
    parser.add_argument(
        "--judge-host",
        nargs="+",
        default=None,
        help="Extra API hosts the verifier may reach, for a judge behind a proxy",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    PersonacodebenchLiteAdapter(
        output_dir=args.output_dir,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=args.task_ids,
        source=args.source,
        judge_hosts=args.judge_host,
    ).run()


if __name__ == "__main__":
    main()
