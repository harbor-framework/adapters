#!/bin/sh
set -eu

cp /solution/cli.py /app/parityctl/cli.py
cp /solution/test_rebuild.py /app/parityctl/test_rebuild.py
python -m parityctl rebuild --packet /app/data/incidents/parity-2026-10 --out /app/output
cd /app
python -m unittest parityctl.test_rebuild
