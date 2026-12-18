#!/usr/bin/env bash
# One real case through the whole pilot, resumable stage by stage.
#
#     bash run_case.sh real/<case>
#
# Stages, each skipped once $OUT/cases/<case>/<stage>.ok exists; the first that fails
# writes <stage>.failed, logs why, and stops this case with exit status 1:
#
#   integrity         sha256sum -c of the case's files (cases/, data/, provenance/) against
#                     $DATA_HOME/SHA256SUMS, and check_real_case.py (video, mask, estimates)
#   task              the adapter generates the task from $DATA_HOME; harbor lint;
#                     check_task.py (structure, configuration, data isolation)
#   submissions       per variant: the transferred submission against $SUBMISSIONS/SHA256SUMS,
#                     check_submission.py (upstream checker and the scorer's gates, against the
#                     variant's expected gate path: expected_gate in lib.sh), and
#                     stage_submission.py (the diagnostic task Harbor's oracle agent submits it with)
#   origdata          a full copy of the case's data for the original scorer (it mounts /data rw)
#   original-<v>      run_original_score.sh: the ORIGINAL scorer on the submission
#   harbor-<v>        harbor trial start -a oracle on the staged task: the Harbor verifier on it
#   verify-<v>        verify_pair.py: same bytes on both sides, exact agreement at atol 0,
#                     reward.json == rewards.convert() of both scorer outputs
#   postcheck         $DATA_HOME and the original side's copy still match SHA256SUMS
#
# A rerun after a failure resumes at the failed stage; scoring stages use a new attempt
# directory each time (original-<v>-a<N>, trial <case>-<v>-a<N>), so nothing is overwritten.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$here/lib.sh"

key="${1:?usage: run_case.sh real/<case>}"
[[ "$key" == real/* ]] || { echo "only real cases: $key" >&2; exit 2; }
name="$(case_name "$key")"
task="$(task_id "$key")"
C="$OUT/cases/$name"
DATASETS="$OUT/datasets/4dcodebench"
STAGED="$OUT/staged"
mkdir -p "$C" "$DATASETS" "$STAGED" "$OUT/trials" "$OUT/orig-data/real"
LOG="$C/run.log"

fail() { mark_failed "$C" "$1" "$2"; log "$LOG" "[$key] FAILED $1: $2"; exit 1; }
start() { log "$LOG" "[$key] $1: start"; }
done_() { mark_ok "$C" "$1" "${2:-ok}"; log "$LOG" "[$key] $1: ok ${2:-}"; }
case_sums() { grep -E "  (cases/$key/|data/$key/|provenance/$key\.json)" "$DATA_HOME/SHA256SUMS"; }

# -- integrity -----------------------------------------------------------------------
if ! stage_done "$C" integrity; then
    start integrity
    n="$(case_sums | wc -l)"
    [ "$n" -gt 0 ] || fail integrity "no entries for $key in $DATA_HOME/SHA256SUMS"
    (cd "$DATA_HOME" && case_sums | sha256sum --quiet -c -) > "$C/integrity.txt" 2>&1 \
        || fail integrity "sha256sum -c: $(head -3 "$C/integrity.txt" | tr '\n' ' ')"
    (cd "$ADAPTER_DIR" && uv run --script scripts/real_pilot/check_real_case.py --upstream "$UPSTREAM" \
        --data-home "$DATA_HOME" "$key" --json "$C/data-check.json") > "$C/data-check.log" 2>&1 \
        || fail integrity "check_real_case.py: $(tail -3 "$C/data-check.log" | tr '\n' ' ')"
    done_ integrity "$n files"
fi

# -- task ------------------------------------------------------------------------------
if ! stage_done "$C" task; then
    start task
    (cd "$ADAPTER_DIR" && uv run 4dcodebench --repo "$UPSTREAM" --cases-root "$DATA_HOME/cases" \
        --data-root "$DATA_HOME/data" --task-ids "$key" --agent-image "$AGENT_IMAGE" \
        --scorer-image "$VERIFIER_IMAGE" --output-dir "$DATASETS" --overwrite) > "$C/generate.log" 2>&1 \
        || fail task "generation: $(tail -3 "$C/generate.log" | tr '\n' ' ')"
    [ -d "$DATASETS/$task" ] || fail task "no $DATASETS/$task after generation"
    harbor lint "$DATASETS/$task" > "$C/lint.txt" 2>&1 || fail task "harbor lint: $(tail -5 "$C/lint.txt" | tr '\n' ' ')"
    (cd "$ADAPTER_DIR" && uv run python scripts/real_pilot/check_task.py --task "$DATASETS/$task" \
        --upstream "$UPSTREAM" --data-home "$DATA_HOME" --agent-image "$AGENT_IMAGE" \
        --scorer-image "$VERIFIER_IMAGE" --json "$C/task-check.json") > "$C/task-check.log" 2>&1 \
        || fail task "check_task.py: $(grep -A3 '"problems"' "$C/task-check.json" 2>/dev/null | tr '\n' ' ')"
    done_ task "$task"
fi

# -- submissions -------------------------------------------------------------------------
if ! stage_done "$C" submissions; then
    start submissions
    for variant in $VARIANTS; do
        sub="$SUBMISSIONS/$name/$variant"
        [ -d "$sub" ] || fail submissions "missing $sub"
        if [ "$variant" = empty ]; then
            [ -z "$(ls -A "$sub")" ] || fail submissions "empty: $sub is not empty"
        else
            (cd "$SUBMISSIONS" && grep -E "[ *]$name/$variant/" SHA256SUMS | sha256sum --quiet -c -) \
                > "$C/submission-$variant-sums.txt" 2>&1 || fail submissions "$variant: differs from SHA256SUMS"
        fi
        expect=(--expect "$(expected_gate "$variant")")
        (cd "$ADAPTER_DIR" && uv run --script scripts/real_pilot/check_submission.py --upstream "$UPSTREAM" \
            --workspace "$sub" --reference "$DATA_HOME/cases/$key/reference.mp4" "${expect[@]}" \
            --json "$C/submission-$variant.json") > "$C/submission-$variant.log" 2>&1 \
            || fail submissions "$variant: check_submission.py: $(tail -5 "$C/submission-$variant.log" | tr '\n' ' ')"
        (cd "$ADAPTER_DIR" && uv run python scripts/real_pilot/stage_submission.py --task "$DATASETS/$task" \
            --submission "$sub" --variant "$variant" --out "$STAGED") >> "$C/stage.log" 2>&1 \
            || fail submissions "$variant: stage_submission.py: $(tail -3 "$C/stage.log" | tr '\n' ' ')"
        harbor lint "$STAGED/$task-diag-$variant" > "$C/lint-$variant.txt" 2>&1 \
            || fail submissions "$variant: harbor lint of the staged task: $(tail -5 "$C/lint-$variant.txt" | tr '\n' ' ')"
    done
    done_ submissions "$VARIANTS"
fi

# -- original side's data copy --------------------------------------------------------------
copy="$OUT/orig-data/$key"
if ! stage_done "$C" origdata; then
    start origdata
    rm -rf "$copy" "$copy.partial"
    cp -a "$DATA_HOME/data/$key" "$copy.partial" && mv "$copy.partial" "$copy" || fail origdata "copy failed"
    done_ origdata "$copy"
fi

# -- scoring, per variant -----------------------------------------------------------------
for variant in $VARIANTS; do
    sub="$SUBMISSIONS/$name/$variant"
    if ! stage_done "$C" "original-$variant"; then
        start "original-$variant"
        attempt=$(( $(ls -d "$C/original-$variant-a"*/ 2>/dev/null | wc -l) + 1 ))
        dir="$C/original-$variant-a$attempt"
        s=$(date +%s)
        SCORER_IMAGE="$SCORER_IMAGE" bash "$here/run_original_score.sh" "$DATA_HOME/cases" "$OUT/orig-data" \
            "$CHECKPOINTS" "$key" "$sub" "$dir" > "$C/original-$variant-a$attempt.log" 2>&1
        rc=$?
        echo "{\"script_exit\": $rc, \"runtime_sec\": $(( $(date +%s) - s ))}" > "$dir.timing.json"
        [ "$rc" -eq 0 ] || fail "original-$variant" "run_original_score.sh exit $rc: $(tail -3 "$C/original-$variant-a$attempt.log" | tr '\n' ' ')"
        done_ "original-$variant" "original-$variant-a$attempt"
    fi
    if ! stage_done "$C" "harbor-$variant"; then
        start "harbor-$variant"
        attempt=$(( $(ls -d "$OUT/trials/$name-$variant-a"*/ 2>/dev/null | wc -l) + 1 ))
        trial="$name-$variant-a$attempt"
        s=$(date +%s)
        harbor trial start -p "$STAGED/$task-diag-$variant" -a oracle --trials-dir "$OUT/trials" \
            --trial-name "$trial" > "$C/harbor-$trial.log" 2>&1
        rc=$?
        echo "{\"harbor_exit\": $rc, \"runtime_sec\": $(( $(date +%s) - s )), \"trial\": \"$trial\"}" > "$C/harbor-$trial.timing.json"
        [ -f "$OUT/trials/$trial/result.json" ] || fail "harbor-$variant" "no result.json (harbor exit $rc): $(tail -3 "$C/harbor-$trial.log" | tr '\n' ' ')"
        done_ "harbor-$variant" "$trial"
    fi
    if ! stage_done "$C" "verify-$variant"; then
        start "verify-$variant"
        original="$C/$(cat "$C/original-$variant.ok")"
        trial="$OUT/trials/$(cat "$C/harbor-$variant.ok")"
        (cd "$ADAPTER_DIR" && uv run python scripts/real_pilot/verify_pair.py --case "$key" --variant "$variant" \
            --submission "$sub" --original "$original" --trial "$trial" --json "$C/verify-$variant.json") \
            > "$C/verify-$variant.log" 2>&1
        rc=$?
        # the human-readable comparison, as 4dcodebench-compare prints it
        (cd "$ADAPTER_DIR" && uv run 4dcodebench-compare --atol 0 --original "$original/results" \
            --harbor "$trial/verifier/4dcodebench/results") > "$C/compare-$variant.txt" 2>&1
        echo "$?" > "$C/compare-$variant.exit"
        [ "$rc" -eq 0 ] || fail "verify-$variant" "$(grep -E '^(FAIL|     )' "$C/verify-$variant.log" | head -6 | tr '\n' ' ')"
        done_ "verify-$variant" "passed"
    fi
done

# -- post-run integrity ---------------------------------------------------------------------
if ! stage_done "$C" postcheck; then
    start postcheck
    (cd "$DATA_HOME" && case_sums | sha256sum --quiet -c -) > "$C/postcheck-data-home.txt" 2>&1 \
        || fail postcheck "the data home changed: $(head -3 "$C/postcheck-data-home.txt" | tr '\n' ' ')"
    (cd "$OUT/orig-data" && grep -E "  data/$key/" "$DATA_HOME/SHA256SUMS" | sed "s#  data/#  #" | sha256sum --quiet -c -) \
        > "$C/postcheck-orig-copy.txt" 2>&1 || fail postcheck "the original side's data copy changed: $(head -3 "$C/postcheck-orig-copy.txt" | tr '\n' ' ')"
    extra="$(cd "$OUT/orig-data" && find "$key" -type f | sort | comm -23 - <(grep -E "  data/$key/" "$DATA_HOME/SHA256SUMS" | sed 's#.*  data/##' | sort))"
    [ -z "$extra" ] || log "$LOG" "[$key] note: the original scorer added files to its data copy: $extra"
    echo "$extra" > "$C/postcheck-orig-added.txt"
    done_ postcheck
fi
mark_ok "$C" done "$(now)"
log "$LOG" "[$key] all stages passed"
