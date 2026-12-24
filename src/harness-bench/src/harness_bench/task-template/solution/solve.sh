#!/bin/bash
# Apply the upstream reference solution as the unprivileged agent user.
set -euo pipefail

exec python3 -B /solution/apply_reference.py
