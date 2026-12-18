#!/bin/sh
set -eu
cd /workspace
test "$(git rev-parse '{gold}^1')" = '{base}'
patch=$(mktemp)
trap 'rm -f "$patch"' EXIT
git diff --binary '{base}' '{gold}' > "$patch"
git apply --binary "$patch"
submit
