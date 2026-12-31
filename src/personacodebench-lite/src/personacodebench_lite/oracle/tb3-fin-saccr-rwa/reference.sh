#!/bin/bash
set -euo pipefail

cp /solution/recalculate_saccr.py /solution/SA_CCR_RUN.md /app/
python /app/recalculate_saccr.py
