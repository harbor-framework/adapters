#!/usr/bin/env bash
# Rerun synthetic cases through both scoring paths after the liquid-world and memory
# changes: the original scorer (run_original_sanity.sh) and the Harbor oracle trial, with
# an exact comparison. Run on the pilot host after vm_setup.sh.
#
#     bash run_synthetic.sh               # every case in $SYNTHETIC_CASES; resumes
#     bash run_synthetic.sh G_02 S_02     # only these cases
#
# Per case, under $SYNTHETIC_OUT/cases/<case>/, each stage is skipped once <stage>.ok exists:
#   fetch     fetch_case.py downloads the case (public datasets, no login) into $SYNTHETIC_HOME
#             and records every file's SHA-256 in $SYNTHETIC_HOME/SHA256SUMS
#   integrity sha256sum -c of the case's entries
#   task      the Harbor task, generated from the pristine data; harbor lint
#   original  run_original_sanity.sh on a hard-link copy of the case data
#             ($SYNTHETIC_OUT/orig-data), so whatever the scorer adds to the scored world
#             never reaches $SYNTHETIC_HOME or the task
#   harbor    harbor trial start -a oracle on the generated task
#   world     the world Harbor handed to the verifier against the pristine reference world:
#             byte-identical, except the empty dynamics/ restored in a liquid-only world
#   compare   4dcodebench-compare --atol 0
# While original and harbor run, `docker stats` is sampled every few seconds
# (memory-<stage>.tsv), and the kernel log's memory-cgroup OOM kills are counted before and
# after (oom-<stage>.txt). Then summarize_synthetic.py writes summary.md, summary.json and
# results.csv, and the evidence is archived as $PILOT_ROOT/synthetic-rerun-evidence.tar.gz.
#
# Cases run one at a time, so the memory readings belong to one scorer. A failed case does
# not stop the others; the script exits 1 if any case failed or missed its expectation.
# Rerun after fixing the cause: finished stages are skipped, and a scoring stage gets a new
# attempt directory (original-a<N>, trial <case>-a<N>) instead of overwriting the last.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$here/lib.sh"
V="$SYNTHETIC_OUT"
DATASETS="$V/datasets/4dcodebench"
mkdir -p "$V/cases" "$V/trials" "$V/orig-data/synthetic" "$DATASETS" "$SYNTHETIC_HOME"
LOG="$V/synthetic.log"
cases=("$@")
[ "${#cases[@]}" -gt 0 ] || read -r -a cases <<< "$SYNTHETIC_CASES"

# -- host ------------------------------------------------------------------------------
if [ ! -f "$V/preflight.ok" ]; then
    bash "$here/preflight.sh" --gpu-container > "$V/preflight.txt" 2>&1
    status=$?
    tail -3 "$V/preflight.txt"
    [ "$status" -eq 0 ] || { log "$LOG" "preflight failed; nothing was run (see $V/preflight.txt)"; exit 1; }
    for path in "$PILOT_ROOT" "$(docker info --format '{{.DockerRootDir}}')"; do
        gib="$(free_gib "$path")"
        [ "${gib:-0}" -ge "$MIN_FREE_GIB_SYNTHETIC" ] \
            || { log "$LOG" "$path: ${gib:-?} GiB free, need $MIN_FREE_GIB_SYNTHETIC"; exit 1; }
    done
    echo "$(now)" > "$V/preflight.ok"
fi
log "$LOG" "synthetic rerun start: ${cases[*]}; scorer memory $SCORER_MEMORY_MB MiB"

# -- helpers ---------------------------------------------------------------------------
kernel_log() { sudo -n dmesg 2>/dev/null || dmesg 2>/dev/null || journalctl -k --no-pager 2>/dev/null; }
oom_count() {
    local text
    text="$(kernel_log)" || true
    if [ -z "$text" ]; then echo unknown; return; fi
    grep -c "Memory cgroup out of memory" <<< "$text" || true
}
# sample_memory <tsv>: one line per running container every few seconds, until killed
sample_memory() {
    while :; do
        docker stats --no-stream --format '{{.Name}}\t{{.MemUsage}}' 2>/dev/null \
            | sed "s/^/$(date +%s)\t/" >> "$1"
        sleep 2
    done
}
sampler=""
stop_sampler() { [ -n "$sampler" ] && { kill "$sampler" 2>/dev/null; wait "$sampler" 2>/dev/null; sampler=""; }; return 0; }
trap stop_sampler EXIT
# measured <case dir> <stage> <command...>: run with the memory sampler and the OOM count
measured() {
    local dir="$1" stage="$2"; shift 2
    rm -f "$dir/memory-$stage.tsv"
    echo "before $(oom_count)" > "$dir/oom-$stage.txt"
    sample_memory "$dir/memory-$stage.tsv" &
    sampler=$!
    local started=$SECONDS
    "$@"
    local rc=$?
    stop_sampler
    echo "after $(oom_count)" >> "$dir/oom-$stage.txt"
    echo "{\"exit\": $rc, \"runtime_sec\": $((SECONDS - started))}" > "$dir/timing-$stage.json"
    return "$rc"
}

# -- one case --------------------------------------------------------------------------
run_case() {
    local case="$1" key="synthetic/$1" task C
    task="$(task_id "$key")"
    C="$V/cases/$case"
    mkdir -p "$C"
    local CL="$C/run.log"
    fail() { mark_failed "$C" "$1" "$2"; log "$CL" "[$key] FAILED $1: $2"; return 1; }
    done_() { mark_ok "$C" "$1" "${2:-ok}"; log "$CL" "[$key] $1: ok ${2:-}"; }
    case_sums() { grep -E "  (cases|data)/$key/" "$SYNTHETIC_HOME/SHA256SUMS"; }
    rm -f "$C"/*.failed

    if ! stage_done "$C" fetch; then
        log "$CL" "[$key] fetch: start"
        (cd "$ADAPTER_DIR" && uv run scripts/fetch_case.py --repo "$UPSTREAM" --root "$SYNTHETIC_HOME" "$key") \
            > "$C/fetch.log" 2>&1 || { fail fetch "fetch_case.py: $(tail -3 "$C/fetch.log" | tr '\n' ' ')"; return 1; }
        done_ fetch "$(du -sh "$SYNTHETIC_HOME/data/$key" | cut -f1)"
    fi

    if ! stage_done "$C" integrity; then
        local n nf
        n="$(case_sums | wc -l)"
        [ "$n" -gt 0 ] || { fail integrity "no entries for $key in $SYNTHETIC_HOME/SHA256SUMS"; return 1; }
        (cd "$SYNTHETIC_HOME" && case_sums | sha256sum --quiet -c -) > "$C/integrity.txt" 2>&1 \
            || { fail integrity "sha256sum -c: $(head -3 "$C/integrity.txt" | tr '\n' ' ')"; return 1; }
        nf="$(find "$SYNTHETIC_HOME/cases/$key" "$SYNTHETIC_HOME/data/$key" -type f | wc -l)"
        [ "$n" -eq "$nf" ] || { fail integrity "$nf files on disk but $n checksums"; return 1; }
        done_ integrity "$n files"
    fi

    if ! stage_done "$C" task; then
        (cd "$ADAPTER_DIR" && uv run 4dcodebench --repo "$UPSTREAM" --cases-root "$SYNTHETIC_HOME/cases" \
            --data-root "$SYNTHETIC_HOME/data" --task-ids "$key" --agent-image "$AGENT_IMAGE" \
            --scorer-image "$VERIFIER_IMAGE" --output-dir "$DATASETS" --overwrite) > "$C/generate.log" 2>&1 \
            || { fail task "generation: $(tail -3 "$C/generate.log" | tr '\n' ' ')"; return 1; }
        [ -d "$DATASETS/$task" ] || { fail task "no $DATASETS/$task after generation"; return 1; }
        harbor lint "$DATASETS/$task" > "$C/lint.txt" 2>&1 \
            || { fail task "harbor lint: $(tail -5 "$C/lint.txt" | tr '\n' ' ')"; return 1; }
        grep -q "^memory_mb = $SCORER_MEMORY_MB\$" "$DATASETS/$task/task.toml" \
            || { fail task "task.toml does not set memory_mb = $SCORER_MEMORY_MB"; return 1; }
        done_ task "$task"
    fi

    if ! stage_done "$C" original; then
        local attempt run copy
        copy="$V/orig-data/$key"
        attempt=$(( $(find "$C" -maxdepth 1 -name 'original-a*' -type d | wc -l) + 1 ))
        while [ -e "$copy/sanity-a$attempt" ]; do attempt=$((attempt + 1)); done
        run="sanity-a$attempt"
        if [ ! -d "$copy" ]; then
            # hard links of the files the scorer reads; the directories are new, so a restored
            # dynamics/ or a tracer cache lands in the copy only
            mkdir -p "$copy.partial" && cp -al "$SYNTHETIC_HOME/data/$key/." "$copy.partial/" && mv "$copy.partial" "$copy" \
                || { fail original "could not copy the case data to $copy"; return 1; }
        fi
        log "$CL" "[$key] original $run: start"
        measured "$C" original env SCORER_IMAGE="$SCORER_IMAGE" SCORER_MEMORY_MB="$SCORER_MEMORY_MB" \
            bash "$ADAPTER_DIR/scripts/run_original_sanity.sh" \
            "$SYNTHETIC_HOME/cases" "$V/orig-data" "$CHECKPOINTS" "$key" "$run" > "$C/original-$run.log" 2>&1
        mkdir -p "$C/original-a$attempt"
        cp -a "$copy/$run/." "$C/original-a$attempt/" 2>/dev/null
        mv "$C/original-$run.log" "$C/original-a$attempt/scorer.log"
        for f in memory-original.tsv oom-original.txt timing-original.json; do
            [ -f "$C/$f" ] && mv "$C/$f" "$C/original-a$attempt/$f"
        done
        [ -f "$C/original-a$attempt/results/reward.json" ] \
            || { fail original "no reward.json: $(tail -3 "$C/original-a$attempt/scorer.log" | tr '\n' ' ')"; return 1; }
        done_ original "original-a$attempt"
    fi

    if ! stage_done "$C" harbor; then
        local attempt name T
        attempt=$(( $(find "$C" -maxdepth 1 -name 'harbor-a*' -type d | wc -l) + 1 ))
        while [ -e "$V/trials/$case-a$attempt" ] || [ -e "$C/harbor-a$attempt" ]; do attempt=$((attempt + 1)); done
        name="$case-a$attempt"
        log "$CL" "[$key] harbor $name: start"
        measured "$C" "harbor" harbor trial start -p "$DATASETS/$task" -a oracle --trials-dir "$V/trials" \
            --trial-name "$name" > "$C/harbor-$name.log" 2>&1
        T="$V/trials/$name"
        mkdir -p "$C/harbor-a$attempt"
        mv "$C/harbor-$name.log" "$C/harbor-a$attempt/harbor.log"
        for f in memory-harbor.tsv oom-harbor.txt timing-harbor.json; do
            [ -f "$C/$f" ] && mv "$C/$f" "$C/harbor-a$attempt/$f"
        done
        echo "$name" > "$C/harbor-a$attempt/trial"
        [ -f "$T/result.json" ] || { fail harbor "no result.json: $(tail -3 "$C/harbor-a$attempt/harbor.log" | tr '\n' ' ')"; return 1; }
        [ -f "$T/verifier/reward.json" ] || { fail harbor "no verifier/reward.json (see $T/verifier/)"; return 1; }
        done_ harbor "harbor-a$attempt"
    fi

    local H T
    H="$C/$(cat "$C/harbor.ok")"
    T="$V/trials/$(cat "$H/trial")"
    if ! stage_done "$C" world; then
        local W="$T/artifacts/workspace/world"
        [ -d "$W" ] || { fail world "no artifacts/workspace/world in $T"; return 1; }
        (cd "$ADAPTER_DIR" && uv run python scripts/real_pilot/summarize_synthetic.py world \
            --reference "$SYNTHETIC_HOME/data/$key/world" --submitted "$W" --json "$C/world.json") \
            > "$C/world.txt" 2>&1 || { fail world "$(tail -3 "$C/world.txt" | tr '\n' ' ')"; return 1; }
        # the copy is checked against the pristine data (kept); its checksum list replaces it
        (cd "$W" && find . -type f -print0 | sort -z | xargs -0 -r sha256sum) > "$T/artifacts/workspace/world.SHA256SUMS"
        rm -rf "${T:?}/artifacts/workspace/world"
        done_ world "$(tail -1 "$C/world.txt")"
    fi

    if ! stage_done "$C" compare; then
        local O="$C/$(cat "$C/original.ok")"
        (cd "$ADAPTER_DIR" && uv run 4dcodebench-compare --atol 0 --original "$O/results" \
            --harbor "$T/verifier/4dcodebench/results" --json "$C/compare.json") > "$C/compare.txt" 2>&1
        local rc=$?
        echo "$rc" > "$C/compare.exit"
        # a numeric difference is reported in the summary, not retried here
        done_ compare "exit $rc"
    fi
    return 0
}

failed=()
for case in "${cases[@]}"; do
    if run_case "$case"; then
        log "$LOG" "$case: done"
    else
        failed+=("$case")
        log "$LOG" "$case: FAILED ($(cat "$V/cases/$case"/*.failed 2>/dev/null | head -1))"
    fi
done

# -- summary and archive ---------------------------------------------------------------
(cd "$ADAPTER_DIR" && uv run python scripts/real_pilot/summarize_synthetic.py summary --out "$V" \
    --data-home "$SYNTHETIC_HOME" --cases "${cases[*]}" --memory-mb "$SCORER_MEMORY_MB") > "$V/summarize.log" 2>&1
summary=$?
cat "$V/summary.md" 2>/dev/null || cat "$V/summarize.log"

{
    echo "recorded $(now)"
    uname -a
    echo "CPUs $(nproc); $(free -g | awk '/Mem:/ {print "memory " $2 " GiB"}')"
    nvidia-smi --query-gpu=index,name,memory.total,driver_version --format=csv,noheader
    docker --version; harbor --version; uv --version
    echo "upstream $(git -C "$UPSTREAM" rev-parse HEAD) dirty=$(git -C "$UPSTREAM" status --porcelain | wc -l)"
    echo "adapters base $(git -C "$ADAPTERS" rev-parse HEAD); overlay list sha256 $(sha256sum "$TRANSFER/OVERLAY.SHA256SUMS" | cut -d' ' -f1)"
    for image in "$SCORER_IMAGE" "$VERIFIER_IMAGE" "$AGENT_IMAGE"; do
        echo "$image $(docker image inspect --format '{{.Id}}' "$image" 2>/dev/null)"
    done
    echo "scorer memory $SCORER_MEMORY_MB MiB; data SHA256SUMS $(sha256sum "$SYNTHETIC_HOME/SHA256SUMS" | cut -d' ' -f1)"
} > "$V/environment.txt" 2>&1
name="synthetic-rerun-evidence"
list="$V/.archive-list"
(cd "$PILOT_ROOT" && {
    find "${V#"$PILOT_ROOT"/}" -maxdepth 1 -type f
    find "${V#"$PILOT_ROOT"/}/cases" -type f -size -50M
    find "${V#"$PILOT_ROOT"/}/trials" -type f -size -20M
    find "${V#"$PILOT_ROOT"/}/datasets" -type f -not -path '*/tests/bench/*' -not -path '*/solution/world/*' \
        -not -path '*/environment/input/*'
    echo "${SYNTHETIC_HOME#"$PILOT_ROOT"/}/SHA256SUMS"
} | grep -v '\.archive-list$' | sort -u) > "$list"
tar -czf "$PILOT_ROOT/$name.tar.gz" -C "$PILOT_ROOT" -T "$list"
(cd "$PILOT_ROOT" && sha256sum "$name.tar.gz" > "$name.tar.gz.sha256")
log "$LOG" "archive: $PILOT_ROOT/$name.tar.gz ($(du -h "$PILOT_ROOT/$name.tar.gz" | cut -f1), $(wc -l < "$list") files)"

if [ "${#failed[@]}" -gt 0 ] || [ "$summary" -ne 0 ]; then
    log "$LOG" "synthetic rerun NOT PASSED: failed cases: ${failed[*]:-none}; summary exit $summary"
    exit 1
fi
log "$LOG" "synthetic rerun PASSED"
