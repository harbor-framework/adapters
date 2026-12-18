#!/usr/bin/env python3
"""Stage a diagnostic copy of a generated task that submits a fixed submission through Harbor's oracle agent.

    python scripts/real_pilot/stage_submission.py --task <datasets/4dcodebench/real-...> \\
        --submission <dir with world/ and solution/, or an empty dir> --variant smoke --out <staging dir>

Writes `<out>/<task>-diag-<variant>/`, a copy of the task in which only the oracle
changes: `solution/solve.sh` copies `solution/submission/world` and
`solution/submission/solution` to `/workspace`, exactly as delivered, so that
`harbor trial start -a oracle` hands the verifier the same bytes the original scorer
scores outside Harbor. An empty submission writes nothing (the gate-closed path).

`environment/`, `tests/` and `instruction.md` are copied unchanged (hard links where
the file system allows) and checked byte for byte against the generated task, so the
agent image and the verifier image are the generated task's. In `task.toml` only the
task name gains `-diag-<variant>` and `[metadata]` gains `diagnostic_submission`.

The staged copy of the submission is made owner-readable and -writable (contents and the
other mode bits unchanged): Harbor collects /workspace with `docker cp`, which fails on a
read-only tree (a frozen, read-only submission once gave the verifier a partial world).

This is a diagnostic: the submission is not an oracle and not a reconstruction.
Also writes `<out>/<task>-diag-<variant>.STAGED.json` with the SHA-256 of every
submitted file and of the copied task trees.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path

SOLVE_SH = """#!/usr/bin/env bash
# DIAGNOSTIC {variant} SUBMISSION for 4DCodeBench {case}: NOT an oracle and not a reconstruction.
#
# Copies the fixed submission staged under /solution/submission to /workspace, as delivered,
# so the Harbor verifier scores the same bytes as the original scorer did outside Harbor.
# Submitted files: {count}; SHA-256 of their sorted "<sha256>  <path>" list: {digest}.
set -euo pipefail
rm -rf /workspace/world /workspace/solution
if [ -d /solution/submission/world ]; then
    cp -a /solution/submission/world /workspace/world
fi
if [ -d /solution/submission/solution ]; then
    cp -a /solution/submission/solution /workspace/solution
    chmod 0755 /workspace/solution/build.sh
fi
echo "diagnostic: submitted the {variant} submission of {case} ({count} files, list sha256 {digest})"
"""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def tree(root: Path) -> dict[str, str]:
    """{posix relative path: sha256} of every file under `root` (empty when it does not exist)."""
    if not root.is_dir():
        return {}
    return {p.relative_to(root).as_posix(): sha256(p) for p in sorted(root.rglob("*")) if p.is_file()}


def listing_digest(files: dict[str, str]) -> str:
    return hashlib.sha256("".join(f"{d}  {p}\n" for p, d in sorted(files.items())).encode()).hexdigest()


def link_or_copy(source: str, target: str) -> None:
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def make_owner_writable(root: Path) -> None:
    """Add u+rw (and u+x on directories) under `root`; keep every other mode bit."""
    for path in [root, *root.rglob("*")]:
        mode = path.stat().st_mode
        extra = stat.S_IRUSR | stat.S_IWUSR | (stat.S_IXUSR if path.is_dir() else 0)
        if mode & extra != extra:
            path.chmod(stat.S_IMODE(mode) | extra)


def submission_files(submission: Path) -> dict[str, str]:
    """The submitted files: world/** and solution/** only (labels beside them are not submitted)."""
    return {f"{top}/{rel}": digest for top in ("world", "solution") for rel, digest in tree(submission / top).items()}


def stage(task: Path, submission: Path, variant: str, out: Path) -> Path:
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", variant):
        raise SystemExit(f"--variant must be lowercase letters, digits and hyphens: {variant!r}")
    target = out / f"{task.name}-diag-{variant}"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    for name in ("environment", "tests"):
        shutil.copytree(task / name, target / name, copy_function=link_or_copy)
    shutil.copy2(task / "instruction.md", target / "instruction.md")

    text = (task / "task.toml").read_text(encoding="utf-8")
    name = re.search(r'^name = "([^"]+)"$', text, re.MULTILINE)
    case = re.search(r'^case = "([^"]+)"$', text, re.MULTILINE)
    if name is None or case is None or text.count("\n[metadata]\n") != 1:
        raise SystemExit(f"{task / 'task.toml'}: no task name, case or single [metadata] table")
    text = text.replace(name.group(0), f'name = "{name.group(1)}-diag-{variant}"', 1)
    text = text.replace("\n[metadata]\n", f'\n[metadata]\ndiagnostic_submission = "{variant}"\n', 1)
    (target / "task.toml").write_text(text, encoding="utf-8", newline="\n")

    files = submission_files(submission)
    solution = target / "solution"
    (solution / "submission").mkdir(parents=True)
    for top in ("world", "solution"):
        if (submission / top).is_dir():
            shutil.copytree(submission / top, solution / "submission" / top)
            make_owner_writable(solution / "submission" / top)
    solve = solution / "solve.sh"
    solve.write_text(SOLVE_SH.format(variant=variant, case=case.group(1), count=len(files),
                                     digest=listing_digest(files)), encoding="utf-8", newline="\n")
    solve.chmod(0o755)

    staged = {top: tree(target / top) for top in ("environment", "tests")}
    original = {top: tree(task / top) for top in ("environment", "tests")}
    if staged != original or (target / "instruction.md").read_bytes() != (task / "instruction.md").read_bytes():
        raise SystemExit("the staged environment/, tests/ or instruction.md differ from the generated task")
    if submission_files(solution / "submission") != files:
        raise SystemExit("the staged submission differs from the source submission")
    record = {
        "task": str(task), "staged": str(target), "case": case.group(1), "variant": variant,
        "label": "diagnostic submission, not an oracle",
        "submission": str(submission), "submitted_files": files, "submitted_list_sha256": listing_digest(files),
        "environment_list_sha256": listing_digest(staged["environment"]),
        "tests_list_sha256": listing_digest(staged["tests"]),
    }
    (out / f"{target.name}.STAGED.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--task", type=Path, required=True)
    parser.add_argument("--submission", type=Path, required=True)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.submission.is_dir():
        parser.error(f"not a directory: {args.submission}")
    print(stage(args.task.resolve(), args.submission.resolve(), args.variant, args.out.resolve()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
