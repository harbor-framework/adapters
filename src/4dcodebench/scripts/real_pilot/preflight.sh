#!/usr/bin/env bash
# Read-only checks of the GPU host before the real-world pilot.
#
#     bash preflight.sh [--gpu-container]
#
# One line per check; exit status 1 if any FAIL. Nothing is installed, downloaded or
# built. --gpu-container also runs `nvidia-smi` inside the scorer image (a few seconds of
# GPU use) to prove the NVIDIA container runtime works; without it no container starts.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
source "$here/lib.sh"
failed=0
ok()   { printf 'ok    %s\n' "$*"; }
warn() { printf 'WARN  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; failed=$((failed + 1)); }

echo "== host"
ok "$(uname -srm); $(. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME")"
ok "CPUs $(nproc), memory $(awk '/MemTotal/ {printf "%.0f GiB", $2 / 1048576}' /proc/meminfo)"
[ "$(awk '/MemTotal/ {print int($2 / 1048576)}' /proc/meminfo)" -ge "$MIN_HOST_MEM_GIB" ] || fail "under $MIN_HOST_MEM_GIB GiB of memory: the scorer alone may use $SCORER_MEMORY_MB MiB"
[ "$(nproc)" -ge 8 ] || fail "under 8 CPUs: the scorer is configured with 8"

echo "== tools"
for tool in git curl tar sha256sum python3 docker uv harbor hf ffmpeg ffprobe nvidia-smi; do
    command -v "$tool" >/dev/null 2>&1 && ok "$tool: $(command -v "$tool")" || fail "$tool not on PATH"
done
if command -v harbor >/dev/null 2>&1; then
    version="$(harbor --version 2>/dev/null | tr -d '\r')"
    [[ "$version" == *"$HARBOR_VERSION"* ]] && ok "harbor $version" || fail "harbor '$version', expected $HARBOR_VERSION"
fi

echo "== GPU and Docker"
if command -v nvidia-smi >/dev/null 2>&1; then
    nvidia-smi --query-gpu=index,name,memory.total,driver_version --format=csv,noheader 2>/dev/null \
        | while read -r line; do ok "GPU $line"; done
    nvidia-smi >/dev/null 2>&1 || fail "nvidia-smi fails"
fi
if docker info >/dev/null 2>&1; then
    ok "docker daemon reachable without sudo"
    docker compose version >/dev/null 2>&1 && ok "$(docker compose version)" || fail "docker compose (v2 plugin) missing"
    docker info --format '{{json .Runtimes}}' | grep -q nvidia && ok "docker has the nvidia runtime" \
        || fail "no nvidia runtime (sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker)"
    root="$(docker info --format '{{.DockerRootDir}}')"
    gib="$(free_gib "$root")"
    [ "${gib:-0}" -ge "$MIN_FREE_GIB_DOCKER" ] && ok "docker root $root: $gib GiB free" \
        || fail "docker root $root: ${gib:-?} GiB free, need $MIN_FREE_GIB_DOCKER"
else
    fail "docker daemon not reachable (sudo usermod -aG docker \$USER, then log in again)"
fi
gib="$(free_gib "$PILOT_ROOT")"
[ "${gib:-0}" -ge "$MIN_FREE_GIB_PILOT" ] && ok "$PILOT_ROOT: $gib GiB free" || fail "$PILOT_ROOT: ${gib:-?} GiB free, need $MIN_FREE_GIB_PILOT"

echo "== revisions"
if [ -d "$UPSTREAM/.git" ]; then
    head="$(git -C "$UPSTREAM" rev-parse HEAD)"
    [ "$head" = "$UPSTREAM_COMMIT" ] && ok "4DCodeBench $head" || fail "4DCodeBench at $head, expected $UPSTREAM_COMMIT"
    [ -z "$(git -C "$UPSTREAM" status --porcelain)" ] && ok "4DCodeBench clean" || fail "4DCodeBench has local changes"
else
    fail "no upstream checkout at $UPSTREAM (vm_setup.sh upstream)"
fi
if [ -d "$ADAPTERS/.git" ]; then
    head="$(git -C "$ADAPTERS" rev-parse HEAD)"
    [ "$head" = "$ADAPTER_BASE_COMMIT" ] && ok "adapters base $head" || fail "adapters at $head, expected $ADAPTER_BASE_COMMIT"
    if [ -f "$TRANSFER/OVERLAY.SHA256SUMS" ]; then
        (cd "$ADAPTERS" && sha256sum -c --quiet "$TRANSFER/OVERLAY.SHA256SUMS" >/dev/null 2>&1) \
            && ok "adapter overlay: $(wc -l < "$TRANSFER/OVERLAY.SHA256SUMS") files as transferred" \
            || fail "adapter overlay differs from OVERLAY.SHA256SUMS"
    else
        fail "no $TRANSFER/OVERLAY.SHA256SUMS"
    fi
else
    fail "no adapter checkout at $ADAPTERS (vm_setup.sh adapters)"
fi

echo "== data and submissions"
if [ -f "$DATA_HOME/SHA256SUMS" ]; then
    (cd "$DATA_HOME" && sha256sum -c --quiet SHA256SUMS >/dev/null 2>&1) \
        && ok "data: $(wc -l < "$DATA_HOME/SHA256SUMS") files match SHA256SUMS" || fail "data differs from SHA256SUMS"
else
    fail "no $DATA_HOME/SHA256SUMS (vm_setup.sh data)"
fi
if [ -f "$SUBMISSIONS/SHA256SUMS" ]; then
    (cd "$SUBMISSIONS" && sha256sum -c --quiet SHA256SUMS >/dev/null 2>&1) \
        && ok "submissions: $(wc -l < "$SUBMISSIONS/SHA256SUMS") files match SHA256SUMS" || fail "submissions differ from SHA256SUMS"
else
    fail "no $SUBMISSIONS/SHA256SUMS (vm_setup.sh data)"
fi
for key in $CASES; do
    name="$(case_name "$key")"
    for path in "cases/$key/reference.mp4" "data/$key/annotation/dynamic_mask.npz" "provenance/$key.json"; do
        [ -f "$DATA_HOME/$path" ] || fail "missing $DATA_HOME/$path"
    done
    count="$(find "$DATA_HOME/data/$key/estimates" -type f 2>/dev/null | wc -l)"
    [ "$count" -eq 7 ] || fail "$key: $count estimate files, expected 7"
    for variant in $VARIANTS; do
        [ -d "$SUBMISSIONS/$name/$variant" ] || fail "missing submission $SUBMISSIONS/$name/$variant"
    done
    ok "$key: video, annotation, 7 estimates, provenance, submissions ($VARIANTS)"
done

echo "== checkpoints"
for file in dinov3-vitl16-pretrain-lvd1689m/model.safetensors tipsv2-l14/model.safetensors \
            video-depth-anything-large/video_depth_anything_vitl.pth raft-large/raft_large_C_T_SKHT_V2.pth \
            cotracker3/scaled_offline.pth moge-3-vitl/model.pt uni3d-l/model.pt; do
    [ -s "$CHECKPOINTS/$file" ] && ok "$file" || fail "missing $CHECKPOINTS/$file (vm_setup.sh checkpoints)"
done

echo "== images"
for image in 4dcb/sim-base:dev "$AGENT_IMAGE" "$SCORER_IMAGE" "$VERIFIER_IMAGE"; do
    docker image inspect "$image" >/dev/null 2>&1 \
        && ok "$image $(docker image inspect --format '{{.Id}}' "$image" | cut -c1-19)" \
        || fail "image $image not built (vm_setup.sh images)"
done
if [ "${1:-}" = "--gpu-container" ]; then
    docker run --rm --gpus 1 --entrypoint nvidia-smi "$SCORER_IMAGE" -L >/dev/null 2>&1 \
        && ok "GPU visible inside $SCORER_IMAGE" || fail "no GPU inside $SCORER_IMAGE (NVIDIA container runtime)"
fi

echo
[ "$failed" -eq 0 ] && echo "preflight: all checks passed" || echo "preflight: $failed check(s) failed"
exit $((failed > 0))
