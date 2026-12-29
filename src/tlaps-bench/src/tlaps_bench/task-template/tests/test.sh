#!/bin/bash
set -euo pipefail
mkdir -p /logs/verifier
# Fail closed even when the checker crashes. The metric can distinguish an
# unavailable checker from a real zero by the absence of proof-unit counts.
rm -f /logs/verifier/reward.json /logs/verifier/module_result.json
echo 0 > /logs/verifier/reward.txt
exec /usr/bin/python3 -I /tests/verify.py /workspace/@TARGET@
