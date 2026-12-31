#!/bin/bash
set -euo pipefail

# Harbor transfers only the declared submission file to this verifier.
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json /logs/verifier/metrics.json

exec python3 /tests/test_outputs.py --prediction /app/prediction.txt --config /tests/config.json
