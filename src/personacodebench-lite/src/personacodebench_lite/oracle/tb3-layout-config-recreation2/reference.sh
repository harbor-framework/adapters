#!/bin/bash
set -euo pipefail

python3 /solution/solve.py
cp /solution/verify_layout.py /app/output/verify_layout.py
python3 /app/output/verify_layout.py

echo "Done!"
