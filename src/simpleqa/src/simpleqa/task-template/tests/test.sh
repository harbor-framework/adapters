#!/bin/bash
set -euo pipefail
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
pip install -q openai>=1.0.0
python /tests/llm_judge.py
