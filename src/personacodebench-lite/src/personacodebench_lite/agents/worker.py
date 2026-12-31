"""Run one upstream episode against a container that Harbor started.

A subprocess, because upstream patches modules and uses SIGALRM. Writes
``session.json``, the record that the Harbor verifier grades.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

from personacodebench.api import load_config
from personacodebench.dataset import materialize

from ..adapter import (
    DEEPSWE_PROFILE,
    LIVE_PROFILE,
    MINI_PROFILE,
    SHELL_PROFILE,
    TB3_PROFILE,
    TOGETHER_PROFILE,
)
from ..source import decode_row
from .deepswe import run_deepswe
from .live import run_live
from .mini import run_mini
from .shell import run_shell
from .terminal import run_terminal
from .together import run_together

EPISODES = {
    DEEPSWE_PROFILE: run_deepswe,
    LIVE_PROFILE: run_live,
    MINI_PROFILE: run_mini,
    SHELL_PROFILE: run_shell,
    TB3_PROFILE: run_terminal,
    TOGETHER_PROFILE: run_together,
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--row", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--container", required=True)
    args = parser.parse_args()

    out = args.output.resolve()
    row = decode_row(json.loads(args.row.read_text()))
    config = load_config(args.config, require_keys=True)
    # Harbor-side runs use upstream's --no-calibration mode.
    os.environ["PERSONACODEBENCH_CALIBRATION_ENABLED"] = "0"
    os.environ["PCB_MODEL"] = config["judge"]["model"]
    with tempfile.TemporaryDirectory(prefix="pcb-") as tmp:
        root = materialize(row, Path(tmp) / "task")
        # Upstream reads the row back from JSON, without the binary assets.
        row = json.loads((root / "row.json").read_text())
        episode = EPISODES[row["interaction"]["profile_id"]]
        session = episode(root, row, config, out, args.container)
    (out / "session.json").write_text(json.dumps(session, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
