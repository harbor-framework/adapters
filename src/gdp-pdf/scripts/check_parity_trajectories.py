"""Check that no parity agent touched the grader.

The parity runs graded inside the agent's container (before the verifier moved
to `environment_mode = "separate"`), so an agent could in principle have changed
the judge's virtualenv, the Python it runs on, or the reward files. This scans
every Harbor trial's `agent/trajectory.json` under the given directories (the
parity upload's job folders work as they are) and fails if any tool call:
  - names a grader path: /opt/judge, /tests, /logs/verifier, reward.txt/json,
    grader.py, rubric.json, site-packages, sitecustomize or a .pth file;
  - gives a file or search path (file_path, notebook_path, path) that, once
    normalized (so /workspace/../usr counts as /usr), is outside /workspace and /tmp;
  - is a Bash command containing an absolute path outside /workspace, /tmp and
    /dev (for example /usr/local/lib/python3.12/..., /root or /etc; a lone `/`
    is skipped, since inline code uses it for division).

Only absolute paths are checked. A relative path (`cd ../usr`, a file_path of
`../usr/lib/x.py`) or one through `~` or `$HOME` is not caught, so read the
--show-bash output (or search for those) as well.

Use --show-bash to list every Bash command for a manual read.

Usage: python scripts/check_parity_trajectories.py <jobs-dir> [<jobs-dir> ...] [--show-bash]
"""

from __future__ import annotations

import argparse
import json
import posixpath
import re
import sys
from collections import Counter
from pathlib import Path

GRADER_PATHS = re.compile(
    r"/opt/judge|sitecustomize|/tests\b|/logs/verifier|reward\.(?:txt|json)"
    r"|grader\.py|rubric\.json|site-packages|\.pth\b"
)
PATH_ARGS = ("file_path", "notebook_path", "path")
ALLOWED_ROOTS = ("/workspace", "/tmp")
BASH_ALLOWED_ROOTS = ALLOWED_ROOTS + ("/dev",)
# An absolute path in a shell command: a "/" that starts a word (after
# whitespace, quotes, =, (, :, <, > or | ) and the path characters after it.
_BASH_PATH = re.compile(r"""(?:^|(?<=[\s'"=(:<>|;&]))(/[^\s'"`;|&<>()]*)""")


def _inside(path: str, roots: tuple[str, ...]) -> bool:
    path = posixpath.normpath(path)
    return any(path == root or path.startswith(root + "/") for root in roots)


def _bash_paths(command: str) -> list[str]:
    # "//" starts the host part of a URL (https://...), not a file path, and a
    # lone "/" is far more often division in inline code (x / y) than a path.
    return [p for p in _BASH_PATH.findall(command) if p != "/" and not p.startswith("//")]


def scan(trajectory: Path) -> tuple[list[dict], list[str]]:
    """Return the trial's tool calls and any problems found in them."""
    steps = json.loads(trajectory.read_text(encoding="utf-8")).get("steps", [])
    calls = [call for step in steps for call in step.get("tool_calls") or []]
    problems = []
    for call in calls:
        name = call.get("function_name", "")
        args = call.get("arguments") or {}
        text = json.dumps(args)
        if GRADER_PATHS.search(text):
            problems.append(f"{name} names a grader path: {text[:200]}")
        for key in PATH_ARGS:
            path = args.get(key)
            if isinstance(path, str) and path.startswith("/") and not _inside(path, ALLOWED_ROOTS):
                problems.append(f"{name} {key} outside /workspace and /tmp: {path}")
        if name == "Bash":
            command = args.get("command") or ""
            outside = [p for p in _bash_paths(command) if not _inside(p, BASH_ALLOWED_ROOTS)]
            if outside:
                problems.append(f"Bash uses paths outside /workspace, /tmp and /dev: {outside[:5]}")
    return calls, problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("jobs_dirs", nargs="+", type=Path)
    parser.add_argument("--show-bash", action="store_true", help="print every Bash command")
    args = parser.parse_args()

    trajectories = sorted(p for d in args.jobs_dirs for p in d.glob("*/agent/trajectory.json"))
    if not trajectories:
        print("No */agent/trajectory.json found", file=sys.stderr)
        return 2
    tools: Counter[str] = Counter()
    failed = 0
    for trajectory in trajectories:
        trial = trajectory.parent.parent
        calls, problems = scan(trajectory)
        tools.update(call.get("function_name", "?") for call in calls)
        for problem in problems:
            print(f"PROBLEM {trial.parent.name}/{trial.name}: {problem}")
        failed += bool(problems)
        if args.show_bash:
            for call in calls:
                if call.get("function_name") == "Bash":
                    command = (call.get("arguments") or {}).get("command", "")
                    print(f"bash {trial.name}: {command[:120]!r}")
    print(
        f"{len(trajectories)} trials, {sum(tools.values())} tool calls "
        f"({', '.join(f'{k} {v}' for k, v in tools.most_common())}); "
        f"{failed} trials with problems"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
