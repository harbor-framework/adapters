#!/usr/bin/env bash
# Score one submission with the ORIGINAL 4DCodeBench scorer, outside Harbor.
#
#     run_original_score.sh <cases root> <data root> <checkpoint dir> <kind>/<case> <submission dir> <out dir>
#
# The original side of the real-world cross-scoring check. <submission dir> holds world/
# and solution/ (or nothing: an empty submission). They are copied, as delivered, to a
# delivered-run workspace under <out dir>/runs/<kind>/<case>/run/workspace/ and scored as
# the manifest entry harness/runtime/score.py writes for a delivered run:
#
#     {"case": "<kind>/<case>", "world": "runs/<kind>/<case>/run/workspace/world",
#      "out": "runs/<kind>/<case>/run"}
#
# in the scorer container the way score.py runs it: /cases (ro), /data (rw), /runs (rw),
# /checkpoints (ro), /manifest.json (ro), [scorer.environment] of the upstream runtime
# template (8 CPUs, 1 GPU, no network; memory SCORER_MEMORY_MB, default 65536 as in the
# generated tasks, where the template's example is 32768) and its task timeouts. Pass a COPY of the
# data root: upstream mounts /data read-write.
#
# Writes <out dir>/results/ (the scorer's reward.json, reward.detail.json and arrays),
# workspace.before.json and workspace.after.json (SHA-256 of every scored file before and
# after scoring), scorer.log, exit_status and manifest.json. <out dir> must not exist.
#
# Environment: SCORER_IMAGE (default 4dcb/scorer:dev, the upstream image; the checkpoints
# are mounted, as upstream does); CUDA_VISIBLE_DEVICES picks the GPU (default --gpus 1).
set -euo pipefail

usage="usage: run_original_score.sh <cases root> <data root> <checkpoint dir> <kind>/<case> <submission dir> <out dir>"
cases="$(cd "${1:?$usage}" && pwd)"
data="$(cd "${2:?$usage}" && pwd)"
checkpoints="$(cd "${3:?$usage}" && pwd)"
case="${4:?$usage}"
submission="$(cd "${5:?$usage}" && pwd)"
out="${6:?$usage}"
image="${SCORER_IMAGE:-4dcb/scorer:dev}"
memory_mb="${SCORER_MEMORY_MB:-65536}"

[ -f "$cases/$case/reference.mp4" ] || { echo "missing $cases/$case/reference.mp4" >&2; exit 2; }
[ -d "$data/$case" ] || { echo "missing $data/$case" >&2; exit 2; }
[ ! -e "$out" ] || { echo "$out exists; pass a new output directory" >&2; exit 2; }
for model in dinov3-vitl16-pretrain-lvd1689m tipsv2-l14 uni3d-l; do
    [ -d "$checkpoints/$model" ] || { echo "missing $checkpoints/$model (scripts/download_checkpoints.sh)" >&2; exit 2; }
done

mkdir -p "$out"
out="$(cd "$out" && pwd)"
run="runs/$case/run"
workspace="$out/$run/workspace"
mkdir -p "$workspace"
for top in world solution; do
    [ -d "$submission/$top" ] && cp -a "$submission/$top" "$workspace/$top"
done
[ -f "$workspace/solution/build.sh" ] && chmod 0755 "$workspace/solution/build.sh"

hash_workspace() {
    python3 - "$workspace" "$1" <<'EOF'
import hashlib, json, sys
from pathlib import Path
root, target = Path(sys.argv[1]), Path(sys.argv[2])
files = {f"{top}/{p.relative_to(root / top).as_posix()}": hashlib.sha256(p.read_bytes()).hexdigest()
         for top in ("world", "solution") if (root / top).is_dir()
         for p in sorted((root / top).rglob("*")) if p.is_file()}
target.write_text(json.dumps(files, indent=2, sort_keys=True) + "\n")
EOF
}
hash_workspace "$out/workspace.before.json"

printf '[{"case": "%s", "world": "%s/workspace/world", "out": "%s"}]\n' "$case" "$run" "$run" > "$out/manifest.json"

threads=()
for name in OMP_NUM_THREADS MKL_NUM_THREADS OPENBLAS_NUM_THREADS NUMEXPR_NUM_THREADS \
            OPENCV_FOR_THREADS_NUM CV_NUM_THREADS; do
    threads+=(--env "$name=8")
done
gpus=(--gpus 1)
[ -n "${CUDA_VISIBLE_DEVICES:-}" ] && gpus=(--gpus "device=$CUDA_VISIBLE_DEVICES")

set +e
docker run --rm --cpus=8 --memory="${memory_mb}m" "${threads[@]}" "${gpus[@]}" --network none \
    --entrypoint python \
    -v "$cases:/cases:ro" -v "$data:/data:rw" -v "$out/runs:/runs:rw" \
    -v "$checkpoints:/checkpoints:ro" -v "$out/manifest.json:/manifest.json:ro" \
    "$image" -m scorer --manifest /manifest.json --task-timeout 1800 --prepare-timeout 600 \
    > "$out/scorer.log" 2>&1
status=$?
set -e
echo "$status" > "$out/exit_status"
# the scorer exits nonzero whenever a world had a failure, a closed gate included: read the results
hash_workspace "$out/workspace.after.json"
if [ -d "$out/$run/results" ]; then
    cp -a "$out/$run/results" "$out/results"
fi
[ -f "$out/results/reward.json" ] && [ -f "$out/results/reward.detail.json" ] \
    || { echo "the original scorer wrote no reward.json/reward.detail.json (exit $status); see $out/scorer.log" >&2; exit 1; }
echo "original scorer exit status $status; results: $out/results"
