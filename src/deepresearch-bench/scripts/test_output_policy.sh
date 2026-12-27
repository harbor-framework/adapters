#!/usr/bin/env bash
# Regression: a directory (or missing file) at /workspace/output.md must score 0.0
# without a judge call or key. Needs the verifier image (tests/Dockerfile).
set -euo pipefail
IMG=${1:-drb2-verifier:latest}
T="$(cd "$(dirname "$0")/../src/deepresearch_bench/task-template/tests" && pwd)"
CFG=$(mktemp)
trap 'rm -f "$CFG"' EXIT
echo "{\"task\":\"t\",\"rubric\":{\"info_recall\":[\"x\"]},\"blocked\":{}}" > "$CFG"
for mode in dir missing; do
  out=$(docker run --rm --entrypoint bash -v "$T/run_test.py:/tests/run_test.py" -v "$CFG:/tests/config.json" "$IMG" -c "mkdir -p /logs/verifier /workspace; [ $mode = dir ] && mkdir /workspace/output.md && echo hi > /workspace/output.md/note; python /tests/run_test.py >/dev/null; cat /logs/verifier/reward.txt")
  [ "$out" = "0.0" ] || { echo "FAIL ($mode): $out"; exit 1; }
  echo "ok: $mode -> 0.0"
done
