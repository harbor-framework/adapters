#!/usr/bin/env bash
# Set up a fresh Linux GPU host for the real-world pilot, one resumable step at a time.
#
#     bash vm_setup.sh            # every step not yet done
#     bash vm_setup.sh <step>     # one step: tools upstream adapters data checkpoints images
#
# Run from the extracted adapter (scripts/real_pilot/), after copying the transfer folder
# to $TRANSFER (pilot.env). A finished step leaves $PILOT_ROOT/setup/<step>.ok and is
# skipped next time; a failed one stops the script with its log under $PILOT_ROOT/setup/.
#
#   tools        uv $UV_VERSION (the official installer, if uv is missing) and Harbor
#                $HARBOR_VERSION as a uv tool
#   upstream     git clone $UPSTREAM_URL at $UPSTREAM_COMMIT (clean)
#   adapters     verify the transfer checksums; clone the adapter bundle at
#                $ADAPTER_BASE_COMMIT and lay the working-tree overlay over it
#   data         unpack the pilot data and submissions; sha256sum -c both
#   checkpoints  upstream scripts/download_checkpoints.sh into $CHECKPOINTS (~6.7 GB;
#                DINOv3 is gated: log in first with `hf auth login`, token never printed)
#   images       scripts/build_images.sh: 4dcb/sim-base, agent, scorer, scorer-checkpoints (~35 min)
#
# Nothing here runs a GPU workload, an agent or a model API.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$here/lib.sh"
S="$PILOT_ROOT/setup"
mkdir -p "$S"
# where the uv installer puts uv, and uv its tools; set here because each step runs in a subshell
export PATH="$HOME/.local/bin:$PATH"

run_step() {
    local step="$1"
    stage_done "$S" "$step" && { echo "setup $step: done before"; return 0; }
    log "$S/setup.log" "setup $step: start"
    # a plain statement, not an `if` condition or the left of `||`: in either of those, bash
    # ignores set -e inside the step, and a failed command before its last would go unnoticed
    local rc
    ( set -e; "step_$step" ) > "$S/$step.log" 2>&1
    rc=$?
    if [ "$rc" -eq 0 ]; then
        mark_ok "$S" "$step" "$(now)"
        log "$S/setup.log" "setup $step: ok"
    else
        mark_failed "$S" "$step" "see $S/$step.log"
        log "$S/setup.log" "setup $step: FAILED (tail of $S/$step.log follows)"
        tail -20 "$S/$step.log"
        exit 1
    fi
}

step_tools() {
    set -e
    command -v uv >/dev/null 2>&1 || curl -LsSf "https://astral.sh/uv/$UV_VERSION/install.sh" | sh
    uv --version
    uv tool install --force "harbor==$HARBOR_VERSION"
    harbor --version
    # --with click: the hf CLI of this version does not start without it
    hf version >/dev/null 2>&1 || uv tool install --force --with click "huggingface_hub[cli]==$HF_HUB_VERSION"
    hf version
    local tool missing=""
    for tool in git docker ffmpeg ffprobe sha256sum python3 tar; do
        command -v "$tool" || missing="$missing $tool"
    done
    [ -z "$missing" ] || { echo "missing:$missing (install them, e.g. sudo apt-get install -y ffmpeg)"; exit 1; }
}

step_upstream() {
    set -e
    [ -d "$UPSTREAM/.git" ] || git clone "$UPSTREAM_URL" "$UPSTREAM"
    git -C "$UPSTREAM" fetch --quiet origin "$UPSTREAM_COMMIT" || true
    git -C "$UPSTREAM" checkout --quiet --detach "$UPSTREAM_COMMIT"
    [ "$(git -C "$UPSTREAM" rev-parse HEAD)" = "$UPSTREAM_COMMIT" ]
    [ -z "$(git -C "$UPSTREAM" status --porcelain)" ]
    git -C "$UPSTREAM" log -1 --format='%H %cI %s'
}

step_adapters() {
    set -e
    (cd "$TRANSFER" && sha256sum -c TRANSFER.SHA256SUMS)
    if [ ! -d "$ADAPTERS/.git" ]; then
        git clone --quiet "$TRANSFER/adapters-4dcodebench.bundle" "$ADAPTERS"
    fi
    git -C "$ADAPTERS" checkout --quiet --detach "$ADAPTER_BASE_COMMIT"
    tar -xzf "$TRANSFER/adapter-overlay.tar.gz" -C "$ADAPTERS"
    # every file of the overlay is the local working tree's, byte for byte
    (cd "$ADAPTERS" && sha256sum -c --quiet "$TRANSFER/OVERLAY.SHA256SUMS" && echo "overlay: $(wc -l < "$TRANSFER/OVERLAY.SHA256SUMS") files ok")
    # no file the overlay does not list differs from the base commit
    (cd "$ADAPTERS" && git status --porcelain -uall -- src/4dcodebench) | awk '{print $2}' | sort > "$S/changed.txt"
    awk '{print $2}' "$TRANSFER/OVERLAY.SHA256SUMS" | sort > "$S/overlay.txt"
    unlisted="$(comm -23 "$S/changed.txt" "$S/overlay.txt")"
    [ -z "$unlisted" ] || { echo "changed but not in the overlay: $unlisted"; exit 1; }
    git -C "$ADAPTERS" status --short
    (cd "$ADAPTER_DIR" && uv sync --frozen && uv run 4dcodebench --help >/dev/null)
}

step_data() {
    set -e
    mkdir -p "$PILOT_ROOT"
    tar -xf "$TRANSFER/real-pilot-data.tar" -C "$PILOT_ROOT"
    tar -xf "$TRANSFER/submissions.tar" -C "$PILOT_ROOT"
    (cd "$DATA_HOME" && sha256sum -c --quiet SHA256SUMS && echo "data: $(wc -l < SHA256SUMS) files ok")
    (cd "$SUBMISSIONS" && sha256sum -c --quiet SHA256SUMS && echo "submissions: $(wc -l < SHA256SUMS) files ok")
}

step_checkpoints() {
    set -e
    if command -v hf >/dev/null 2>&1; then
        hf auth whoami >/dev/null 2>&1 || { echo "not logged in to Hugging Face: run 'hf auth login' (DINOv3 is gated)"; exit 1; }
    else
        echo "hf CLI missing: uv tool install 'huggingface_hub[cli]', then hf auth login"; exit 1
    fi
    bash "$UPSTREAM/scripts/download_checkpoints.sh" "$CHECKPOINTS"
    find "$CHECKPOINTS" -maxdepth 2 -type f -printf '%s %p\n' | sort -k2
}

step_images() {
    set -e
    local root gib
    root="$(docker info --format '{{.DockerRootDir}}')"
    gib="$(free_gib "$root")"
    [ "${gib:-0}" -ge "$MIN_FREE_GIB_BUILD" ] || { echo "docker root $root: ${gib:-?} GiB free, need $MIN_FREE_GIB_BUILD to build"; exit 1; }
    bash "$ADAPTER_DIR/scripts/build_images.sh" "$UPSTREAM" "$CHECKPOINTS"
    docker image ls --filter reference='4dcb/*' --format '{{.Repository}}:{{.Tag}} {{.ID}} {{.Size}}'
}

steps=(tools upstream adapters data checkpoints images)
if [ $# -gt 0 ]; then
    rm -f "$S/$1.ok"
    run_step "$1"
else
    for step in "${steps[@]}"; do run_step "$step"; done
    echo "setup complete; next: bash $here/preflight.sh"
fi
