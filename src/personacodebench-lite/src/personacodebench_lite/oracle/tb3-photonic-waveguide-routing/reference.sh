#!/bin/bash
set -euo pipefail

python3 /solution/solve.py
cp /solution/publish_routing.py /app/publish_routing.py
python3 /app/publish_routing.py --candidate /app/routing_candidate_1.json
