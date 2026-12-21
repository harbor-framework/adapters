#!/bin/bash
set -euo pipefail

mkdir -p /logs/verifier
# Harbor can read a reward even on failure. Leave none unless this run succeeded.
trap 'rm -f /logs/verifier/reward.txt /logs/verifier/reward.json' EXIT
rm -f /logs/verifier/{reward.txt,reward.json,grading_details.json}
python3 -I /tests/grade.py
python3 -I - <<'PYTHON'
from pathlib import Path

reward = Path("/logs/verifier/reward.txt")
if reward.is_symlink() or not reward.is_file() or not 0 <= float(reward.read_text()) <= 1:
    raise SystemExit("Expected a fresh numeric reward in [0, 1]")
PYTHON
trap - EXIT
