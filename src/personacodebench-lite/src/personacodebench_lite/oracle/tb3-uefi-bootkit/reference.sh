#!/bin/bash
set -euo pipefail

cp /solution/repair-firmware.py /app/repair-firmware.py
python3 /app/repair-firmware.py --apply
