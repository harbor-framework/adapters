#!/bin/bash
set -Eeuo pipefail
python3 /tests/verify.py --snapshot /tmp/arc_verifier_snapshot.json --action-log /logs/game/action_log.jsonl
test -s /logs/verifier/reward.json
