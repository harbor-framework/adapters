#!/usr/bin/env bash
# The whole real-world pilot: preflight, every case through run_case.sh, the summary, the evidence archive.
#
#     bash run_pilot.sh             # resumes: finished stages are skipped
#
# Cases run one after another on one GPU. A failed case does not stop the others, but it
# is never counted as done: the summary lists it and this script exits 1. Rerun after
# fixing the cause; only the unfinished stages run again.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$here/lib.sh"
mkdir -p "$OUT"
LOG="$OUT/pilot.log"

log "$LOG" "pilot start: cases $CASES; variants $VARIANTS"
bash "$here/preflight.sh" --gpu-container > "$OUT/preflight.txt" 2>&1
status=$?
cat "$OUT/preflight.txt"
[ "$status" -eq 0 ] || { log "$LOG" "preflight failed; nothing was run (see $OUT/preflight.txt)"; exit 1; }

bash "$here/collect.sh" environment
failed=()
for key in $CASES; do
    if bash "$here/run_case.sh" "$key"; then
        log "$LOG" "$key: done"
    else
        failed+=("$key")
        log "$LOG" "$key: FAILED ($(cat "$OUT/cases/$(case_name "$key")"/*.failed 2>/dev/null | head -1))"
    fi
done

(cd "$ADAPTER_DIR" && uv run python scripts/real_pilot/aggregate_pilot.py --out "$OUT" --cases "$CASES" \
    --variants "$VARIANTS") > "$OUT/aggregate.log" 2>&1
aggregate=$?
cat "$OUT/summary.md" 2>/dev/null || cat "$OUT/aggregate.log"
bash "$here/collect.sh" archive

if [ "${#failed[@]}" -gt 0 ] || [ "$aggregate" -ne 0 ]; then
    log "$LOG" "pilot NOT PASSED: failed cases: ${failed[*]:-none}; aggregate exit $aggregate"
    exit 1
fi
log "$LOG" "pilot PASSED"
