#!/bin/bash
set -euo pipefail

cp /solution/answer.py /app/answer.py
python3 /app/answer.py
python3 /app/answer.py --check
