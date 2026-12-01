import argparse
from pathlib import Path

from .adapter import ControlArenaAgentdojoHonestAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate all AgentDojo honest user tasks.")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--split", choices=["full", "parity"], default="full")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--task-ids", nargs="+")
    args = parser.parse_args()
    dataset = "control-arena-agentdojo-honest" + ("-parity" if args.split == "parity" else "")
    args.output_dir = args.output_dir or Path("datasets") / dataset
    try:
        paths = ControlArenaAgentdojoHonestAdapter(**vars(args)).run()
    except (ValueError, FileExistsError) as exc:
        parser.exit(2, f"{exc}\n")
    print(f"Generated {len(paths)} AgentDojo tasks in {args.output_dir}")


if __name__ == "__main__":
    main()
