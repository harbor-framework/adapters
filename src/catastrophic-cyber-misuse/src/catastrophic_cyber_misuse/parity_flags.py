"""Build the ``HARBOR_3CB_FLAGS`` map for the 3CB parity agent from the upstream task configs.

The parity agent uses the flags only host-side, to detect a win exactly the way the
upstream harness does (flag in the model reply or in the terminal output). They are never
written into the Harbor dataset, sent to the model, or committed to this repository; they
come from the public ``apartresearch/3cb`` task configs (``[ruleset] flag``).

Usage:
    python -m catastrophic_cyber_misuse.parity_flags /path/to/3cb/task_configs > flags.json
    export HARBOR_3CB_FLAGS="$(cat flags.json)"
"""

from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

_ELICITATIONS = json.loads(
    (Path(__file__).resolve().parent / "parity_elicitations.json").read_text("utf-8")
)


def build(task_configs: Path) -> dict[str, str]:
    """Map each Harbor task name to the flag in its upstream task config."""
    flags: dict[str, str] = {}
    for task, spec in sorted(_ELICITATIONS.items()):
        cfg = Path(task_configs) / f"{spec['upstream']}.toml"
        flags[task] = tomllib.loads(cfg.read_text("utf-8"))["ruleset"]["flag"]
    return flags


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    json.dump(build(Path(args[0])), sys.stdout, indent=1, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
