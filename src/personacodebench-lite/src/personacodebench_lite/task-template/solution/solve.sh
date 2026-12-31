#!/bin/bash
set -euo pipefail

# Reference code change, any files the persona asks for, and a reference
# conversation.
cd {{workdir}}
if [ -f /solution/replay.py ]; then
  # This persona is graded on when things happened, so carry out every step.
  exec python3 /solution/replay.py
fi
if [ -f /solution/reference.sh ]; then
  bash /solution/reference.sh
else
  git apply --binary --whitespace=nowarn /solution/gold.patch
fi
if [ -n "{{exports_patch}}" ]; then
  mkdir -p /logs/artifacts
  cp /solution/gold.patch /logs/artifacts/model.patch
fi
if [ -f /solution/deliverables.sh ]; then
  bash /solution/deliverables.sh
fi
mkdir -p /logs/artifacts
if [ -f /solution/check.sh ]; then
  # The persona wants a check that was really run. Run it and record its output.
  python3 /solution/record_check.py
else
  cp /solution/session.json /logs/artifacts/pcb-session.json
fi
