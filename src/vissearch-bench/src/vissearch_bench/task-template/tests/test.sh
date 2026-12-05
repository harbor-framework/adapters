#!/bin/bash
set -euo pipefail
mkdir -p /logs/verifier
# verify.py writes scores to /logs/verifier/reward.txt and reward.json.
exec python /tests/verify.py
