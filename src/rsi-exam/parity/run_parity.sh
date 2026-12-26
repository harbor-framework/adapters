#!/usr/bin/env bash
# RSI-Exam parity runner: one side x one run, identical settings on both sides.
#
#   run_parity.sh <harbor|original> <run-label> <sanity|full>
#
# Expects this layout under $W (default ~/work):
#   $W/adapters  this repository; tasks generated with `uv run rsi-exam --split parity
#                --output-dir $W/adapters/datasets/rsi-exam`
#   $W/orig      aiming-lab/RSI-Exam at 085036f, with the same 22 tasks (dataset revision
#                66f54935) downloaded into $W/orig/tasks
#
# Model credentials: export them before running, as `harbor agent auth claude-code`
# describes. They are passed to the agent container; never written to disk or logs here.
#
# Required (recorded in the run manifest):
#   MODEL           exact model id
#   AGENT_VERSION   pinned Claude Code CLI version
#   MAX_BUDGET_USD  per-trial hard spend cap
#   ALLOWED_HOSTS   space-separated model API host(s); the only egress the agent gets
# Optional: N_CONCURRENT (default 8 = batch size), W (default ~/work)
#
# Tasks run in fixed batches of N_CONCURRENT (one `harbor run` per batch).
set -euo pipefail

SIDE=${1:?side: harbor|original}; RUN=${2:?run label}; SCOPE=${3:?sanity|full}
: "${MODEL:?}" "${AGENT_VERSION:?}" "${MAX_BUDGET_USD:?}" "${ALLOWED_HOSTS:?}"
N=${N_CONCURRENT:-8}
W=${W:-$HOME/work}
export PATH=$HOME/.local/bin:$PATH

case $SIDE in
  harbor)   DS=$W/adapters/datasets/rsi-exam; PROTO=$W/adapters/src/rsi-exam/src/rsi_exam/protocol ;;
  original) DS=$W/orig/tasks;                 PROTO=$W/orig/infra/prompts ;;
  *) echo "bad side $SIDE" >&2; exit 2 ;;
esac

# Agreed 3h window, applied identically on both sides (upstream default is 12h).
export ARB_PROGRAM=$PROTO/autoresearch.md
export ARB_BUDGET_PY=$PROTO/budget.py
export ARB_AGENT_TIMEOUT_SEC=10800
export ARB_OUTPUT_TOKEN_LIMIT=500000
AGENT_TIMEOUT_MULT=0.25   # 43200s * 0.25 = 10800s

HOSTS=()
for h in $ALLOWED_HOSTS; do HOSTS+=(--allow-agent-host "$h"); done

SANITY=(bbo_simopt_inventory qec_decoder_arena johnson1991_leighton_graph_coloring
        finscope_dcf_valuation tidal_friction_inverse game2048_policy_search)
if [ "$SCOPE" = sanity ]; then TASKS=("${SANITY[@]}"); else mapfile -t TASKS < <(ls "$DS"); fi

OUT=$W/jobs/parity/$SCOPE/$SIDE/$RUN
mkdir -p "$OUT"
if compgen -G "$OUT/*/*/result.json" >/dev/null; then
  echo "refusing: $OUT already has results (check existing runs before replacing)" >&2; exit 3
fi

python3 - "$OUT/manifest.json" <<EOF
import json, subprocess, sys, datetime
def sh(c):
    try: return subprocess.run(c, shell=True, capture_output=True, text=True).stdout.strip()
    except Exception: return None
json.dump({
  "side": "$SIDE", "run": "$RUN", "scope": "$SCOPE", "dataset_dir": "$DS", "protocol_dir": "$PROTO",
  "started_utc": datetime.datetime.utcnow().isoformat() + "Z",
  "harbor_version": sh("harbor --version 2>/dev/null | tail -1"),
  "docker_version": sh("docker version --format {{.Server.Version}}"),
  "upstream_commit": sh("git -C $W/orig rev-parse HEAD"),
  "dataset_revision": "66f54935eaa576e27dae446f74c2ce17875c14da",
  "agent": "claude-code", "agent_version": "$AGENT_VERSION", "model": "$MODEL",
  "allowed_hosts": "$ALLOWED_HOSTS".split(),
  "max_budget_usd_per_trial": "$MAX_BUDGET_USD", "batch_size": $N,
  "agent_timeout_multiplier": $AGENT_TIMEOUT_MULT, "ARB_AGENT_TIMEOUT_SEC": 10800,
  "ARB_OUTPUT_TOKEN_LIMIT": 500000,
  "agent_kwargs": {"disallowed_tools": "WebSearch,WebFetch", "reasoning_effort": "max"},
  "tasks": "${TASKS[*]}".split(),
}, open(sys.argv[1], "w"), indent=2)
EOF

echo "=== $(date -u +%FT%TZ) start side=$SIDE run=$RUN scope=$SCOPE tasks=${#TASKS[@]}"
b=0
for ((i = 0; i < ${#TASKS[@]}; i += N)); do
  b=$((b + 1)); INC=()
  for t in "${TASKS[@]:i:N}"; do INC+=(-i "$t"); done
  echo "=== $(date -u +%FT%TZ) batch $b: ${TASKS[*]:i:N}"
  harbor run -p "$DS" "${INC[@]}" -a claude-code -m "$MODEL" -n "$N" -y \
    --job-name "batch$b" \
    --agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" \
    --ak prompt_template_path="$PROTO/autoresearch.j2" \
    --extra-docker-compose "$PROTO/mount.yaml" \
    --ak version="$AGENT_VERSION" \
    --ak max_budget_usd="$MAX_BUDGET_USD" \
    --ak disallowed_tools="WebSearch,WebFetch" \
    --ak reasoning_effort=max \
    --ae ANTHROPIC_DEFAULT_OPUS_MODEL="$MODEL" \
    --ae ANTHROPIC_DEFAULT_SONNET_MODEL="$MODEL" \
    --ae ANTHROPIC_DEFAULT_HAIKU_MODEL="$MODEL" \
    --ae CLAUDE_CODE_SUBAGENT_MODEL="$MODEL" \
    "${HOSTS[@]}" \
    -o "$OUT" || echo "=== batch $b exited non-zero ($?)"
done
echo "=== $(date -u +%FT%TZ) end side=$SIDE run=$RUN"
