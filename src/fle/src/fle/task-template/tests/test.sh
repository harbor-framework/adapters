#!/bin/bash
set -euo pipefail
# Writes /logs/verifier/reward.json only after authenticated successful verification.
if [ -f /tests/require_offline.py ]; then
    python3 /tests/require_offline.py
fi
python3 /tests/verify.py
