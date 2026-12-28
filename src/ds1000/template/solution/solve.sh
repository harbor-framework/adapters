#!/bin/sh
set -eu

# Write reference solution into the answer file named in instruction.md.
mkdir -p "$(dirname {answer_file})"
cat <<'PY' > {answer_file}
{patch}
PY
