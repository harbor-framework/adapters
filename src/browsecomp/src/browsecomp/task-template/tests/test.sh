#!/bin/bash
set -Eeuo pipefail

mkdir -p /logs/verifier
# Never let a previous invocation's reward survive a verifier failure.
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json

set +e
python3 /tests/test_outputs.py
exit_code=$?
set -e

case "$exit_code" in
    0) printf '1\n' > /logs/verifier/reward.txt ;;
    10) printf '0\n' > /logs/verifier/reward.txt ;;
    *)
        echo "Verifier failed (exit $exit_code); no benchmark reward written" >&2
        exit "$exit_code"
        ;;
esac
chmod 664 /logs/verifier/reward.txt
