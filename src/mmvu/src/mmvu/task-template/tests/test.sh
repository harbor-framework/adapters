#!/bin/bash
# Writes /logs/verifier/reward.json. A judge failure writes no reward and exits
# non-zero, so Harbor reports an error instead of a wrong answer.
set -euo pipefail

export PYTHONDONTWRITEBYTECODE=1
exec python3 /tests/mmvu_verify.py
