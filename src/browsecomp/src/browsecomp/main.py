"""Export public scaffolds or launch private BrowseComp runtime tasks."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .adapter import BrowseCompAdapter

logger = logging.getLogger(__name__)
ADAPTER_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT_DIR = ADAPTER_ROOT.parent.parent / "datasets" / "browsecomp-scaffolds"


def parse_task_ids(raw_task_ids: list[str] | None) -> set[int] | None:
    if not raw_task_ids:
        return None
    parsed = set()
    for item in raw_task_ids:
        for token in item.split(","):
            token = (
                token.strip().removeprefix("browsecomp/").removeprefix("browsecomp_")
            )
            if token:
                parsed.add(int(token))
    return parsed or None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Export content-free BrowseComp scaffolds."
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--split", choices=("test", "parity"), default="test")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--task-ids", nargs="*")
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["run"]:
        from .runtime import main as run

        return run(arguments[1:])
    if arguments[:1] == ["audit"]:
        from .answer_sources import audit_path

        parser = argparse.ArgumentParser(prog="browsecomp audit")
        parser.add_argument("path", type=Path)
        parser.add_argument("--output", type=Path)
        args = parser.parse_args(arguments[1:])
        result = audit_path(args.path)
        report = json.dumps(result, indent=2) + "\n"
        if args.output:
            args.output.write_text(report, encoding="utf-8")
        else:
            print(report, end="")
        return {"no-indicators-found": 0, "indicators-found": 1, "inconclusive": 2}.get(
            str(result["status"]), 2
        )
    args = build_parser().parse_args(arguments)
    try:
        task_ids = parse_task_ids(args.task_ids)
        if args.split == "parity":
            prefix = set(range(1, 31))
            task_ids = prefix if task_ids is None else task_ids & prefix
            if not task_ids:
                raise ValueError("No requested task IDs belong to parity rows 1-30")
        BrowseCompAdapter(
            args.output_dir,
            limit=args.limit,
            task_ids=task_ids,
            overwrite=args.overwrite,
        ).run()
    except (OSError, ValueError, KeyError) as exc:
        logger.error("Scaffold export failed: %s", exc)
        return 1
    return 0
