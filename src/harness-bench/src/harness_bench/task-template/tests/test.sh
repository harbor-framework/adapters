#!/bin/bash
# Grade the frozen submission with the unmodified upstream grader.
# hb_verify.py writes /logs/verifier/reward.json. On an infrastructure failure
# it writes no reward and exits non-zero, so Harbor reports an error, not a 0.
set -euo pipefail

export PYTHONPATH=/opt/harnessbench PYTHONDONTWRITEBYTECODE=1
exec python3 /tests/hb_verify.py
