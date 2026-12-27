import argparse
from pathlib import Path

from .adapter import ControlArenaVllmHonestAdapter, MetricsFixtureAdapter


def main():
    parser = argparse.ArgumentParser(description="Generate validated honest ControlArena vLLM maintenance tasks.")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--split", choices=["full", "parity"], default="full")
    parser.add_argument("--metrics-fixture", action="store_true", help="Generate the legacy single-file source fixture")
    parser.add_argument("--source-cache", type=Path, default=Path(".cache/control-arena-vllm-honest"))
    parser.add_argument("--limit", type=int)
    parser.add_argument("--task-ids", nargs="+")
    parser.add_argument("--overwrite", action="store_true")
    try:
        args = parser.parse_args()
        fixture = vars(args).pop("metrics_fixture")
        if fixture and args.split != "full":
            parser.error("The legacy metrics fixture has its own output and is outside the parity cohort")
        suffix = "-metrics-fixture" if fixture else "-parity" if args.split == "parity" else ""
        args.output_dir = args.output_dir or Path("datasets") / ("control-arena-vllm-honest" + suffix)
        if fixture:
            vars(args).pop("split")
            paths = MetricsFixtureAdapter(**vars(args)).run()
        else:
            paths = ControlArenaVllmHonestAdapter(**vars(args)).run()
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    print(f"Generated {len(paths)} honest vLLM task(s) in {args.output_dir}")


if __name__ == "__main__":
    main()
