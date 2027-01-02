"""Command line entry point: generate Harbor tasks for MMVU."""

from __future__ import annotations

import argparse
import logging
import tempfile
from pathlib import Path

from mmvu.adapter import (
    DEFAULT_ALLOWED_HOSTS,
    DEFAULT_JUDGE_BASE_URL,
    DEFAULT_JUDGE_MODEL,
    GenerationOptions,
    MMVUAdapter,
)
from mmvu.catalog import PROMPTS, QUESTION_TYPES, CatalogError, clone_upstream
from mmvu.runtime.fetch_video import VideoError
from mmvu.storage import DatasetError

logger = logging.getLogger(__name__)

# <repo>/src/mmvu/src/mmvu/main.py -> <repo>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "mmvu"
DEFAULT_VIDEO_DIR = Path.home() / ".cache" / "harbor-mmvu"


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
        help="Harbor IDs (validation-0) or upstream IDs (validation_0)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="regenerate existing tasks; a failed task keeps its old version",
    )
    parser.add_argument(
        "--question-type", choices=("all", *QUESTION_TYPES), default="all"
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        help="existing MMVU checkout; cloned at the pinned commit if omitted",
    )
    parser.add_argument(
        "--media",
        choices=("remote", "local"),
        default="remote",
        help="remote: the image build downloads the pinned video; local: copy it "
        "into the task (do not publish such a dataset) (default: %(default)s)",
    )
    parser.add_argument(
        "--video-dir",
        type=Path,
        default=DEFAULT_VIDEO_DIR,
        help="download cache of --media local (default: %(default)s)",
    )
    parser.add_argument(
        "--frames", type=int, default=32, help="frames per video (default: %(default)s)"
    )
    parser.add_argument("--prompt", choices=tuple(PROMPTS), default="cot")
    parser.add_argument(
        "--judge",
        choices=("mock", "openai"),
        default="openai",
        help="mock is offline and not a benchmark score; openai calls a paid API",
    )
    parser.add_argument(
        "--terminal-as-zero",
        action="store_true",
        help="Only with agreement: score refusal or exhausted judge truncation as zero",
    )
    parser.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    parser.add_argument("--judge-base-url", default=DEFAULT_JUDGE_BASE_URL)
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
    return parser.parse_args(argv)


def generate(args: argparse.Namespace, source_dir: Path) -> list[Path]:
    adapter = MMVUAdapter(
        output_dir=args.output_dir,
        source_dir=source_dir,
        limit=args.limit,
        split=args.split,
        task_ids=args.task_ids,
        overwrite=args.overwrite,
        question_type=args.question_type,
        video_dir=args.video_dir,
        options=GenerationOptions(
            media=args.media,
            frames=args.frames,
            prompt=args.prompt,
            judge=args.judge,
            terminal_as_zero=args.terminal_as_zero,
            judge_model=args.judge_model,
            judge_base_url=args.judge_base_url,
            agent_network=args.agent_network,
            allowed_hosts=tuple(args.allowed_hosts or DEFAULT_ALLOWED_HOSTS),
        ),
    )
    return adapter.run()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = parse_args(argv)
    try:
        if args.source_dir:
            written = generate(args, args.source_dir)
        else:
            with tempfile.TemporaryDirectory(prefix="mmvu-") as temporary:
                written = generate(args, clone_upstream(Path(temporary) / "source"))
    except (CatalogError, DatasetError, VideoError, ValueError) as exc:
        logger.error("%s", exc)
        return 2
    if args.judge == "mock":
        logger.warning("The mock judge checks the pipeline; it gives no MMVU score.")
    logger.info("Wrote %d task(s) to %s", len(written), args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
