#!/usr/bin/env bash
# Reproduce the MCP Atlas parity experiment: the upstream agent through the original runner
# and through Harbor, on the 24-task parity split, with one shared model gateway and judge.
#
# Required environment:
#   ATLAS_UPSTREAM_DIR   scaleapi/mcp-atlas checkout at a0b3c97, with services/agent-harness built
#                        (npm ci && npm run build)
#   PARITY_PROVIDER_KEY  API key for the model provider (DeepSeek)
#   GITHUB_TOKEN         read-only GitHub token, for the eight GitHub-backed tasks
# Optional:
#   RUNS (default 3)     paired runs after the smoke stage; RUNS=0 runs the smoke stage only
#   PARITY_PROVIDER_URL  default https://api.deepseek.com/v1/chat/completions
#   PARITY_MODEL         default deepseek-flash
#   PARITY_GATEWAY_HOST  address of this host reachable from Docker containers
#                        (default: primary IPv4 address)
#   ATLAS_DATASET        local MCP-Atlas.parquet instead of downloading from Hugging Face
#   OUT                  output directory (default jobs/mcp-atlas-parity/<timestamp>). Pointing it
#                        at an earlier run resumes it: finished upstream trials and complete
#                        Harbor stages are kept, and only the rest runs.
#
# Run from the adapters repository root:  bash src/mcp-atlas/parity/run_parity.sh
set -euo pipefail
umask 077
here=$(cd -- "$(dirname -- "$0")" && pwd)
adapter=$(dirname -- "$here")
upstream=$(cd -- "${ATLAS_UPSTREAM_DIR:?Set ATLAS_UPSTREAM_DIR to a scaleapi/mcp-atlas checkout}" && pwd)
: "${PARITY_PROVIDER_KEY:?Set PARITY_PROVIDER_KEY}"
: "${GITHUB_TOKEN:?Set GITHUB_TOKEN (read-only) for the GitHub-backed parity tasks}"
runs=${RUNS:-3}
model=${PARITY_MODEL:-deepseek-flash}
provider_url=${PARITY_PROVIDER_URL:-https://api.deepseek.com/v1/chat/completions}
gateway_host=${PARITY_GATEWAY_HOST:-$(ip -4 route get 1.1.1.1 | awk '{for (i=1;i<NF;i++) if ($i=="src") {print $(i+1); exit}}')}
port=${PARITY_GATEWAY_PORT:-18114}
out=${OUT:-jobs/mcp-atlas-parity/$(date -u +%Y%m%d-%H%M%S)}
mkdir -p "$out"
out=$(cd -- "$out" && pwd)
# Upstream agent revision and the six smoke-stage tasks (four credential-free, two GitHub).
revision=a0b3c97962e5b5e5b5dd7c519cdd699e9804ac16
smoke_ids=(68993ef3cf3e953b8ab83fa9 689cd6f8522029b7ad7b2026 689f4d693e212e8ef3390740
           68993ef3cf3e953b8ab83fdf 68a398aa2f58036e8d45ee11 6897a6002b64a8c831efa301)

cd -- "$out"
exec > >(tee -a terminal.log) 2>&1
echo "MCP Atlas parity output: $out"
test "$(git -C "$upstream" rev-parse HEAD)" = "$revision" || { echo "Upstream checkout must be at $revision." >&2; exit 1; }
test -d "$upstream/services/agent-harness/dist" || { echo "Build services/agent-harness first." >&2; exit 1; }
docker info > /dev/null
echo "Harbor $(harbor --version), model $model, $runs paired run(s)"

# 1. Tasks: the frozen 24-task parity split, with network access for the agent and its tools.
if [[ ! -d tasks/full ]]; then
  uv run --locked --project "$adapter" mcp-atlas --split parity --public-agent-network \
    --scorer "$upstream/services/scoring/score_claims.py" ${ATLAS_DATASET:+--dataset "$ATLAS_DATASET"} \
    --output-dir tasks/full
  mkdir -p tasks/smoke
  for id in "${smoke_ids[@]}"; do cp -a "tasks/full/$id" tasks/smoke/; done
fi

# 2. Harness archive for the Harbor side (same build as the original side).
tar -czf harness.tar.gz -C "$upstream/services/agent-harness" dist node_modules

# 2b. Sandbox for the original side: the "sandbox" stage of the task environment Dockerfile,
# so both sides use the same tool servers (see sandbox-fix/fix_servers.py).
export ATLAS_SANDBOX_IMAGE=mcp-atlas-sandbox:parity
docker build --quiet --target sandbox -t "$ATLAS_SANDBOX_IMAGE" \
  "tasks/full/$(ls tasks/full | head -n 1)/environment" > /dev/null

# 3. Shared gateway. Only the gateway process sees the provider key.
token=$(openssl rand -hex 32)
PARITY_PROVIDER_URL="$provider_url" PARITY_PROVIDER_KEY="$PARITY_PROVIDER_KEY" PARITY_MODEL="$model" \
  PARITY_GATEWAY_TOKEN="$token" PARITY_USAGE_LOG="$out/usage.jsonl" \
  PARITY_GATEWAY_HOST="$gateway_host" PARITY_GATEWAY_PORT="$port" \
  uv run --no-project --with jsonschema python "$here/gateway.py" > gateway.log 2>&1 &
gateway_pid=$!
unset PARITY_PROVIDER_KEY
trap 'kill "$gateway_pid" 2>/dev/null || true' EXIT
gateway="http://$gateway_host:$port"
for _ in $(seq 60); do
  curl -fsS --max-time 2 "$gateway/health" -o /dev/null 2>/dev/null && break
  kill -0 "$gateway_pid"; sleep 1
done
curl -fsS --max-time 2 "$gateway/health" -o /dev/null

export ATLAS_MODEL="$model" ATLAS_AGENT_API_KEY="$token" ATLAS_UPSTREAM_REVISION="$revision"
export ATLAS_HARNESS_ARCHIVE="$out/harness.tar.gz" GITHUB_TOKEN
export EVAL_LLM_MODEL="$model" EVAL_LLM_BASE_URL="$gateway/judge" EVAL_LLM_API_KEY="$token"

# A trial that fails (for example the harness's 1800 s timeout) is retried up to three times,
# matching the Harbor side's max_retries: 3. Trials that already finished are kept on resume.
upstream_done() {
  python3 -c 'import json, sys; sys.exit(0 if json.load(open(sys.argv[1])).get("raw_conversation_history") else 1)' "$1" 2>/dev/null
}
run_upstream() {
  local phase=$1 subset=$2 id output attempt
  for id in $(ls "tasks/$subset"); do
    output="jobs/upstream/$phase/$id.json"
    for attempt in 1 2 3 4; do
      upstream_done "$output" && break
      echo "Upstream $phase $id, attempt $attempt"
      ATLAS_AGENT_BASE_URL="$gateway/upstream" uv run --locked --project "$adapter" --with aiohttp \
        --with python-dotenv python "$here/upstream_trial.py" --upstream-dir "$upstream" \
        --task "tasks/$subset/$id/environment/atlas-parity-task.json" --output "$output" || true
    done
    upstream_done "$output" || { echo "Upstream $phase $id failed four attempts." >&2; return 1; }
  done
}

harbor_complete() {
  python3 - "$out/jobs/harbor/$1" "$(ls "tasks/$2" | wc -l)" <<'PY'
import json, sys
from pathlib import Path
trials = [json.loads(p.read_text()) for p in Path(sys.argv[1]).glob("*/result.json")]
ok = len(trials) == int(sys.argv[2]) and not any(t.get("exception_info") for t in trials)
sys.exit(0 if ok else 1)
PY
}
run_harbor() {
  local phase=$1 subset=$2
  if harbor_complete "$phase" "$subset"; then echo "Harbor $phase already complete; kept."; return 0; fi
  rm -rf "$out/jobs/harbor/$phase"
  cat > "harbor-$phase.yaml" <<EOF
jobs_dir: $out/jobs/harbor
n_attempts: 1
n_concurrent_trials: 1
retry:
  max_retries: 3
environment:
  type: docker
  delete: true
verifier:
  disable: true
agents:
  - import_path: mcp_atlas.parity_agent:AtlasAgent
    model_name: $model
datasets:
  - path: $out/tasks/$subset
EOF
  ATLAS_AGENT_BASE_URL="$gateway/harbor" PYTHONPATH="$adapter/src${PYTHONPATH:+:$PYTHONPATH}" \
    harbor run --yes -c "harbor-$phase.yaml" --job-name "$phase"
  python3 - "$out/jobs/harbor/$phase" "$(ls "tasks/$subset" | wc -l)" <<'PY'
import json, sys
from pathlib import Path
trials = [json.loads(p.read_text()) for p in Path(sys.argv[1]).glob("*/result.json")]
failed = [t for t in trials if t.get("exception_info")]
if len(trials) != int(sys.argv[2]) or failed:
    raise SystemExit(f"Harbor stage incomplete: {len(trials)} trials, {len(failed)} failed.")
PY
}

# 4. Each stage runs both sides at the same time, one task at a time per side.
run_stage() {
  local phase=$1 subset=$2 upstream_pid harbor_pid failed=0
  mkdir -p logs
  echo "Stage $phase: running both sides."
  run_upstream "$phase" "$subset" > "logs/$phase-upstream.log" 2>&1 & upstream_pid=$!
  run_harbor "$phase" "$subset" > "logs/$phase-harbor.log" 2>&1 & harbor_pid=$!
  wait "$harbor_pid" || failed=1
  wait "$upstream_pid" || failed=1
  if (( failed )); then echo "Stage $phase failed. See logs/$phase-*.log." >&2; return 1; fi
}

score() {
  PYTHONPATH="$upstream/services/scoring" uv run --no-project --with aiohttp --with pandas \
    --with matplotlib --with tqdm --with tenacity --with nest-asyncio --with python-dotenv \
    python "$here/score.py" "$out" "$@"
}

run_stage smoke smoke
score smoke
phases=()
for i in $(seq 1 "$runs"); do run_stage "run-$i" full; phases+=("run-$i"); done
if (( ${#phases[@]} )); then score "${phases[@]}"; fi

# 5. Which model served the run, per side (from the gateway's response log).
python3 - <<'PY'
import collections, json
served = collections.Counter()
for line in open("usage.jsonl"):
    entry = json.loads(line)
    served[(entry["side"], entry.get("model"), entry.get("system_fingerprint"))] += 1
for (side, model, fingerprint), count in sorted(served.items()):
    print(f"served {side}: model={model} fingerprint={fingerprint} calls={count}")
PY
echo "Done. Scores: $out/scores.json"
