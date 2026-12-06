#!/bin/bash
set -uo pipefail

# Harbor transfers the declared submission file to this source path.
PREDICTION="/app/prediction.txt"
TEST_OUTPUTS="/tests/test_outputs.py"
CONFIG="/tests/config.json"

mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt

if [ ! -f "$PREDICTION" ] || [ -L "$PREDICTION" ]; then
    echo "Prediction must be a regular submission file: $PREDICTION"
    exit 0
fi

# All scoring, answer configuration, and judge credentials remain in this env.
python3 "$TEST_OUTPUTS" --prediction "$PREDICTION" --config "$CONFIG"
EXIT_CODE=$?

if [ $EXIT_CODE -ne 0 ]; then
    echo "Verification script failed with exit code $EXIT_CODE"
    echo 0 > /logs/verifier/reward.txt
fi

echo "Final reward:"
cat /logs/verifier/reward.txt
