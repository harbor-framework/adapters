"""Run an episode worker under upstream's interaction clock.

A separate process, so that cancelling a Harbor trial can interrupt it and let
upstream stop the whole worker group.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
from pathlib import Path

from personacodebench.time_limit import run_bounded


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with (args.output / "worker.log").open("w") as log:
        receipt = run_bounded(
            args.command[1:],
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
            log=log,
            seconds=args.seconds,
            phase_file=args.output / "evaluation-clock.json",
        )
    (args.output / "time-limit.json").write_text(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
