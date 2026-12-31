#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD/parity:$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONDONTWRITEBYTECODE=1
unset CLAUDE_CODE_MAX_OUTPUT_TOKENS MAX_THINKING_TOKENS
version=2.1.352
model=${DEEPSEEK_MODEL:-deepseek-flash}
source_file=$(realpath "${FSO_SOURCE:?Set FSO_SOURCE to the pinned jsonl}")
out="${FSO_RUNS:-$PWD/runs}"
mkdir -p "$out"
out=$(realpath "$out")
phase=${1:?Use pilot or full}
side=${2:?Use prepare, inspect, harbor, oracle or nop}
run=${3:-1}
[[ $run =~ ^[1-9][0-9]*$ ]] || exit 2
tasks="$out/tasks-$phase"
concurrency=${FSO_N:-32}
[[ $concurrency =~ ^[1-9][0-9]*$ ]] || { echo 'FSO_N must be a positive integer' >&2; exit 2; }
selection=()
case "$phase" in
  pilot) pilot=true
    ids=$(python -c 'import sys; from task import samples; print(",".join(s.id for s in samples(sys.argv[1], True)))' "$source_file")
    selection=(--task-ids "$ids");;
  full) pilot=false;;
  *) exit 2;;
esac
if [[ "$side" == prepare ]]; then
    python -m frontierscience_olympiad.main --source "$source_file" --output-dir "$tasks" "${selection[@]}" --prebuilt --overwrite
fi
python parity/verify.py "$source_file" "$tasks" "$phase" --prebuilt
[[ "$side" != prepare ]] || exit 0
name="$phase-$side-$run"
[[ ! -e "$out/$name" ]] || { echo "Run already exists: $name" >&2; exit 1; }
args=(-p "$tasks" -n "$concurrency" -y -o "$out" --job-name "$name" --max-retries 3)
case "$side" in
  inspect|harbor|oracle) : "${JUDGE_MODEL:?missing JUDGE_MODEL}" "${JUDGE_API_KEY:?missing JUDGE_API_KEY}" "${JUDGE_BASE_URL:?missing JUDGE_BASE_URL}";;
  nop) export JUDGE_MODEL=unused JUDGE_API_KEY=unused JUDGE_BASE_URL=http://127.0.0.1:1/v1;;
  *) exit 2;;
esac
if [[ $side == inspect || $side == harbor ]]; then
    : "${DEEPSEEK_BASE_URL:?set self-hosted Anthropic base URL}" "${DEEPSEEK_API_KEY:?set solver token}"
    export DEEPSEEK_BASE_URL="${DEEPSEEK_BASE_URL%/}"
    [[ $DEEPSEEK_BASE_URL == http*://* && $DEEPSEEK_BASE_URL != */v1 && $DEEPSEEK_BASE_URL != */messages && $model =~ ^[a-zA-Z0-9_.-]+$ ]] || exit 2
    [[ $DEEPSEEK_API_KEY != "$JUDGE_API_KEY" ]] || exit 2
fi
case "$side" in
  inspect)
    inspect eval parity/task.py@olympiad --model none -T source="$source_file" \
      -T output="$out/$name" -T pilot="$pilot" -T version="$version" -T agent_model="$model" \
      --max-samples "$concurrency" --retry-on-error 3 --log-dir "$out/logs/$name" --display plain;;
  harbor)
    harbor run "${args[@]}" -a claude-code -m "deepseek/$model" \
      --ak version="$version" --ak disable_web_search=true \
      --ae "ANTHROPIC_BASE_URL=$DEEPSEEK_BASE_URL" \
      --ae 'ANTHROPIC_AUTH_TOKEN=${DEEPSEEK_API_KEY}' --agent-setup-timeout-multiplier 3;;
  oracle|nop) harbor run "${args[@]}" -a "$side";;
esac
