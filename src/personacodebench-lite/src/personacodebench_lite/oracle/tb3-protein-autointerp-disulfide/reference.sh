#!/bin/bash
set -euo pipefail

cp /solution/save_predictions.py /app/save_predictions.py
python /solution/solve.py
