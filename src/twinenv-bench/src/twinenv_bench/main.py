"""CLI entry point for generating TwinEnv-Bench Harbor tasks and dataset.toml."""
from __future__ import annotations

import argparse
from pathlib import Path
from .adapter import TwinEnvBenchAdapter


def write_dataset_toml(output_dir: Path, task_dirs: list[Path]) -> None:
    lines = [
        "# Harbor v0.26 dataset manifest for tracelite-ai/twinenv-bench",
        "# After publishing tasks (harbor publish --tasks-only), run `harbor sync --upgrade` to populate SHA-256 digests.",
        "",
        "[dataset]",
        'name = "tracelite-ai/twinenv-bench"',
        'description = "TwinEnv-Bench v2.0 (Open-93 Verified): 93 Explicit-Contract Balanced-3 counterfactual OS environment adaptation tasks (31 mechanisms x 3 tasks) across 2 paired base/target cells = 186 Harbor tasks. Prebuilt public GHCR images (ghcr.io/tracelite-ai/twinenv-v2:*; zero local base build). Primary metric: End-to-End Target Pass@1 (P0, all 93 tasks, refusals = 0). Oracle: 186/186 (Mean = 1.000, 0 exceptions)."',
        'keywords = ["twinenv-bench", "environment-adaptation", "coding-agents", "counterfactual", "os-sandbox"]',
        "[[dataset.authors]]",
        'name = "TraceLite AI"',
        'email = "contact@tracelite.ai"',
        "",
    ]
    for td in sorted(task_dirs):
        lines.extend([
            "[[tasks]]",
            f'name = "tracelite-ai/twinenv-bench__{td.name}"',
            'digest = "sha256:0000000000000000000000000000000000000000000000000000000000000000"',
            "",
        ])
    (output_dir / "dataset.toml").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Harbor tasks for TwinEnv-Bench")
    parser.add_argument("--source-dir", type=Path, required=True, help="Path to TwinEnv-Bench repo/data directory")
    parser.add_argument("--output-dir", type=Path, required=True, help="Output directory for Harbor dataset")
    parser.add_argument("--tasks", nargs="+", help="Optional subset of canonical task IDs")
    parser.add_argument("--cells", default="base,target", help="Comma-separated cells (default: base,target)")
    args = parser.parse_args()

    adapter = TwinEnvBenchAdapter(source_dir=args.source_dir, output_dir=args.output_dir)
    cells = tuple(c.strip() for c in args.cells.split(",") if c.strip())
    generated = adapter.generate(task_ids=args.tasks, cells=cells)
    write_dataset_toml(args.output_dir, generated)
    print(f"Generated {len(generated)} Harbor tasks in {args.output_dir}")


if __name__ == "__main__":
    main()
