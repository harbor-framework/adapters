#!/usr/bin/env bash
# Record the host environment, or archive the pilot's evidence with a checksum.
#
#     bash collect.sh environment    # $OUT/environment.txt
#     bash collect.sh archive        # $PILOT_ROOT/real-pilot-evidence.tar.gz and its .sha256
#
# The archive holds the reports, logs, original-scorer results and Harbor trials, the
# staged-task records, the generated tasks' configuration files and the submissions'
# checksums. It leaves out what can be rebuilt or is large: the reference data copies
# (tests/bench/, orig-data/, the staged tasks' copies) and nothing of the checkpoints or
# images. No token or credential is read or written.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$here/lib.sh"
mkdir -p "$OUT"

environment() {
    {
        echo "recorded $(now)"
        uname -a
        (. /etc/os-release && echo "$PRETTY_NAME")
        echo "CPUs $(nproc); $(free -g | awk '/Mem:/ {print "memory " $2 " GiB"}')"
        nvidia-smi --query-gpu=index,name,memory.total,driver_version --format=csv,noheader
        docker --version; docker compose version
        harbor --version; uv --version; python3 --version; ffmpeg -version | head -1
        echo "upstream $(git -C "$UPSTREAM" rev-parse HEAD) dirty=$(git -C "$UPSTREAM" status --porcelain | wc -l)"
        echo "adapters base $(git -C "$ADAPTERS" rev-parse HEAD); overlay files $(wc -l < "$TRANSFER/OVERLAY.SHA256SUMS")"
        echo "overlay list sha256 $(sha256sum "$TRANSFER/OVERLAY.SHA256SUMS" | cut -d' ' -f1)"
        for image in 4dcb/sim-base:dev "$AGENT_IMAGE" "$SCORER_IMAGE" "$VERIFIER_IMAGE"; do
            echo "$image $(docker image inspect --format '{{.Id}} {{.Size}}' "$image" 2>/dev/null)"
        done
        echo "checkpoints:"; (cd "$CHECKPOINTS" && find . -type f -name '*.pt*' -o -type f -name '*.safetensors' | sort | xargs -r sha256sum)
        echo "data SHA256SUMS $(sha256sum "$DATA_HOME/SHA256SUMS" | cut -d' ' -f1)"
        echo "submissions SHA256SUMS $(sha256sum "$SUBMISSIONS/SHA256SUMS" | cut -d' ' -f1)"
        df -h "$PILOT_ROOT" "$(docker info --format '{{.DockerRootDir}}')"
    } > "$OUT/environment.txt" 2>&1
    echo "environment: $OUT/environment.txt"
}

archive() {
    local name="real-pilot-evidence"
    local list="$OUT/.archive-list"
    (cd "$PILOT_ROOT" && {
        find out -maxdepth 1 -type f
        find out/cases -type f
        find out/trials -type f -not -path '*/artifacts/workspace/*' 2>/dev/null
        find out/trials -type f -path '*/artifacts/workspace/*' -size -20M 2>/dev/null
        find out/staged -maxdepth 1 -name '*.STAGED.json'
        find out/datasets -type f -not -path '*/tests/bench/*' -not -path '*/environment/input/*' 2>/dev/null
        echo "4dcb/SHA256SUMS"; find 4dcb/provenance -type f
        echo "submissions/SHA256SUMS"
        find setup -type f 2>/dev/null
    } | grep -v '\.archive-list$' | sort -u) > "$list"
    tar -czf "$PILOT_ROOT/$name.tar.gz" -C "$PILOT_ROOT" -T "$list"
    (cd "$PILOT_ROOT" && sha256sum "$name.tar.gz" > "$name.tar.gz.sha256")
    echo "archive: $PILOT_ROOT/$name.tar.gz ($(du -h "$PILOT_ROOT/$name.tar.gz" | cut -f1), $(wc -l < "$list") files)"
    cat "$PILOT_ROOT/$name.tar.gz.sha256"
}

case "${1:-}" in
    environment) environment ;;
    archive) archive ;;
    *) echo "usage: collect.sh environment|archive" >&2; exit 2 ;;
esac
