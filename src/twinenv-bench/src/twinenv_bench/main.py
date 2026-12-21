"""CLI entry point for generating TwinEnv-Bench Harbor tasks and dataset.toml."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

from .adapter import DEFAULT_SOURCE_COMMIT, TwinEnvBenchAdapter

_DEFAULT_SKIP_NAMES = {".DS_Store", ".git", "__pycache__", ".pytest_cache"}


def compute_task_content_hash(task_dir: Path) -> str:
    """Compute Harbor-compatible SHA-256 content hash for a generated task directory."""
    try:
        from harbor.publisher.packager import Packager  # type: ignore[import-not-found]
    except ImportError:
        Packager = None
    if Packager is not None:
        digest, _ = Packager.compute_content_hash(task_dir)
        return f"sha256:{digest}"

    root = task_dir.resolve()
    files: list[Path] = []
    for single in ("task.toml", "instruction.md", "README.md", "trajectory.json"):
        p = root / single
        if p.is_file():
            files.append(p)
    for subdir in ("environment", "tests", "solution", "steps"):
        d = root / subdir
        if d.is_dir():
            for p in d.rglob("*"):
                if p.is_file() and not any(part in _DEFAULT_SKIP_NAMES for part in p.relative_to(root).parts):
                    files.append(p)
    files.sort(key=lambda p: p.relative_to(root).as_posix())
    outer = hashlib.sha256()
    for f in files:
        rel = f.relative_to(root).as_posix()
        inner = hashlib.sha256()
        with f.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                inner.update(chunk)
        outer.update(f"{rel}\0{inner.hexdigest()}\n".encode())
    return f"sha256:{outer.hexdigest()}"


def write_dataset_toml(output_dir: Path, task_dirs: list[Path], *, split: str = "full") -> None:
    suffix = (
        " (parity subset: 31 mechanisms x 1 task x 2 cells = 62 Harbor tasks)"
        if split == "parity"
        else " (93 tasks x 2 paired base/target cells = 186 Harbor tasks)"
    )
    lines = [
        "# Harbor dataset manifest for tracelite-ai/twinenv-bench",
        "",
        "[dataset]",
        'name = "tracelite-ai/twinenv-bench"',
        (
            'description = "TwinEnv-Bench v1.0 (Open-93 Verified): Explicit-Contract Balanced-3 '
            f"counterfactual OS environment adaptation benchmark{suffix}. Backed by digest-pinned "
            'public GHCR images (ghcr.io/tracelite-ai/twinenv-v2:*@sha256:...). Primary metric: '
            'End-to-End Target Pass@1 (P0, refusals = 0; 1:1 aligned with Harbor mean reward). '
            'Oracle: 62/62 (1.000) parity bundle submitted; 186/186 (1.000) locally verified."'
        ),
        'keywords = ["twinenv-bench", "environment-adaptation", "coding-agents", "counterfactual", "os-sandbox"]',
        "[[dataset.authors]]",
        'name = "TraceLite AI"',
        'email = "contact@tracelite.ai"',
        "",
    ]
    for td in sorted(task_dirs):
        digest = compute_task_content_hash(td)
        lines.extend(
            [
                "[[tasks]]",
                f'name = "tracelite-ai/twinenv-bench__{td.name}"',
                f'digest = "{digest}"',
                "",
            ]
        )
    (output_dir / "dataset.toml").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="twinenv-bench",
        description="Generate Harbor tasks for TraceLite-AI/TwinEnv-Bench v1.0",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Output directory for generated Harbor task directories and dataset.toml",
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="Local TwinEnv-Bench repository/data directory (auto-clones pinned commit if omitted)",
    )
    parser.add_argument(
        "--source-commit",
        default=DEFAULT_SOURCE_COMMIT,
        help=f"Pinned TwinEnv-Bench commit when auto-cloning (default: {DEFAULT_SOURCE_COMMIT})",
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="Dataset split: 'full' (93 tasks / 186 cells) or 'parity' (31 mechanisms / 62 cells)",
    )
    parser.add_argument(
        "--task-ids",
        "--tasks",
        dest="task_ids",
        nargs="+",
        default=None,
        help="Optional subset of canonical TwinEnv-Bench task IDs",
    )
    parser.add_argument(
        "--cells",
        default="base,target",
        help="Comma-separated cells to emit (default: base,target)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limit number of canonical tasks converted (each emits len(cells) Harbor tasks)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        default=False,
        help="Overwrite existing task directories if present",
    )
    args = parser.parse_args()

    adapter = TwinEnvBenchAdapter(
        output_dir=args.output_dir,
        source_dir=args.source_dir,
        source_commit=args.source_commit,
        split=args.split,
    )
    try:
        cells = tuple(c.strip() for c in args.cells.split(",") if c.strip())
        task_dirs = adapter.run(
            task_ids=args.task_ids,
            cells=cells,
            limit=args.limit,
            overwrite=args.overwrite,
        )
        write_dataset_toml(args.output_dir, task_dirs, split=args.split)
        print(f"Generated {len(task_dirs)} Harbor tasks ({args.split} split) in {args.output_dir}")
    finally:
        adapter.close()


if __name__ == "__main__":
    main()
