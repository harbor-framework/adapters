# Shared helpers of the real-world pilot scripts. Sourced, not run.
#
# Loads the configuration from $PILOT_ENV (default: pilot.env beside this file) and
# defines logging, stage markers and the case-name helpers.

PILOT_SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PILOT_ENV="${PILOT_ENV:-$PILOT_SCRIPTS/pilot.env}"
if [ ! -f "$PILOT_ENV" ]; then
    echo "no configuration at $PILOT_ENV: cp $PILOT_SCRIPTS/pilot.env.example $PILOT_SCRIPTS/pilot.env and edit it" >&2
    exit 2
fi
# shellcheck source=/dev/null
source "$PILOT_ENV"
# defaults for a pilot.env written before these settings existed; exported because
# run_original_score.sh runs as its own process
SCORER_MEMORY_MB="${SCORER_MEMORY_MB:-65536}"
MIN_HOST_MEM_GIB="${MIN_HOST_MEM_GIB:-72}"
export SCORER_MEMORY_MB
# the synthetic rerun (run_synthetic.sh)
SYNTHETIC_CASES="${SYNTHETIC_CASES:-B_09 B_11 B_13 B_14 B_19 B_28 G_02 S_02 B_01}"
SYNTHETIC_HOME="${SYNTHETIC_HOME:-$PILOT_ROOT/4dcb-synthetic}"
SYNTHETIC_OUT="${SYNTHETIC_OUT:-$PILOT_ROOT/synthetic-out}"
MIN_FREE_GIB_SYNTHETIC="${MIN_FREE_GIB_SYNTHETIC:-80}"

# real/abc_130k_01 -> abc_130k_01 ; -> real-abc-130k-01 (the adapter's task_id_for)
case_name() { echo "${1#*/}"; }
task_id() { echo "$1" | tr 'A-Z' 'a-z' | sed -E 's#[^a-z0-9]+#-#g; s#^-+##; s#-+$##'; }

# the gate path a diagnostic variant must take (check_submission.py --expect): smoke opens
# both gates; empty closes the video gate (no_video); derive_submission.py's variants close
# the video gate (shortvideo) or only the world gate (nodynamics, invalidworld)
expected_gate() {
    case "$1" in
        smoke) echo open ;;
        empty) echo no_video ;;
        shortvideo) echo video_mismatch ;;
        nodynamics) echo no_world ;;
        invalidworld) echo invalid_world ;;
        *) echo "unknown diagnostic variant: $1" >&2; return 1 ;;
    esac
}

now() { date -u +%FT%TZ; }
# log <file> <message...>: to stdout and appended to <file>
log() { local file="$1"; shift; echo "$(now) $*" | tee -a "$file"; }

# a stage is done when <dir>/<stage>.ok exists; a failure leaves <dir>/<stage>.failed
stage_done() { [ -f "$1/$2.ok" ]; }
mark_ok() { rm -f "$1/$2.failed"; echo "${3:-ok}" > "$1/$2.ok"; }
mark_failed() { echo "$3" > "$1/$2.failed"; }

# free GiB on the file system holding a path
free_gib() { df -Pk "$1" 2>/dev/null | awk 'NR==2 {printf "%d", $4 / 1048576}'; }
