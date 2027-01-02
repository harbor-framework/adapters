"""Command line entry point: generate Harbor tasks for Harness-Bench."""

from __future__ import annotations

import argparse
import logging
import tempfile
from pathlib import Path

from harness_bench.adapter import (
    DEFAULT_ALLOWED_HOSTS,
    GenerationOptions,
    HarnessBenchAdapter,
    SelectionError,
)
from harness_bench.catalog import CatalogError, clone_upstream
from harness_bench.overrides import EXCLUSIONS
from harness_bench.storage import DatasetError

logger = logging.getLogger(__name__)

# <repo>/src/harness-bench/src/harness_bench/main.py -> <repo>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "harness-bench"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="dataset directory (default: %(default)s)",
    )
    parser.add_argument("--split", choices=("all", "parity"), default="all")
    parser.add_argument("--limit", type=int, help="generate only the first N tasks")
    parser.add_argument(
        "--task-ids",
        nargs="+",
        metavar="ID",
        help="Harbor IDs (general-028-...) or upstream IDs (028-...)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="regenerate existing tasks; a failed task keeps its old version",
    )
    parser.add_argument(
        "--suite", choices=("all", "general", "multimodal"), default="all"
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        help="existing Harness-Bench checkout; cloned at the pinned commit if omitted",
    )
    parser.add_argument(
        "--allow-unpinned",
        action="store_true",
        help="accept a different or modified upstream checkout (development only)",
    )
    parser.add_argument(
        "--include-excluded",
        action="store_true",
        help="also generate excluded tasks; read the reasons in the README first",
    )
    parser.add_argument(
        "--list-excluded", action="store_true", help="print excluded tasks and exit"
    )
    parser.add_argument(
        "--agent-network",
        choices=("allowlist", "public", "no-network"),
        default="allowlist",
        help="network of the agent phase (default: %(default)s)",
    )
    parser.add_argument(
        "--allowed-host",
        action="append",
        dest="allowed_hosts",
        metavar="HOST",
        help="model API host for the allowlist; repeatable "
        f"(default: {', '.join(DEFAULT_ALLOWED_HOSTS)})",
    )
    parser.add_argument(
        "--judge-model", help="enable the bounded semantic judge with this model"
    )
    parser.add_argument(
        "--judge-base-url", help="OpenAI-compatible base URL of the semantic judge"
    )
    return parser.parse_args(argv)


def generate(args: argparse.Namespace, benchmark_root: Path) -> list[Path]:
    adapter = HarnessBenchAdapter(
        output_dir=args.output_dir,
        benchmark_root=benchmark_root,
        limit=args.limit,
        task_ids=args.task_ids,
        overwrite=args.overwrite,
        suite=args.suite,
        split=args.split,
        include_excluded=args.include_excluded,
        allow_unpinned=args.allow_unpinned,
        options=GenerationOptions(
            agent_network=args.agent_network,
            allowed_hosts=tuple(args.allowed_hosts or DEFAULT_ALLOWED_HOSTS),
            judge_model=args.judge_model,
            judge_base_url=args.judge_base_url,
        ),
    )
    return adapter.run()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = parse_args(argv)
    if args.list_excluded:
        for task_id, exclusion in EXCLUSIONS.items():
            print(f"{task_id}\t{exclusion.kind}\t{exclusion.reason}")
        return 0
    try:
        if args.source_dir:
            written = generate(args, args.source_dir)
        else:
            with tempfile.TemporaryDirectory(prefix="harness-bench-") as temporary:
                written = generate(args, clone_upstream(Path(temporary) / "source"))
    except (CatalogError, DatasetError, SelectionError, ValueError) as exc:
        logger.error("%s", exc)
        return 2
    logger.info("Wrote %d task(s) to %s", len(written), args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
