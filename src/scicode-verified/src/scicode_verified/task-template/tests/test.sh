#!/bin/bash
set -eu

reward_path="${SCV_REWARD_PATH:-/logs/verifier/reward.json}"
reward_dir="$(dirname -- "$reward_path")"

clear_results() {
    rm -f -- "$reward_path" "$reward_dir/reward.txt" "$reward_dir/metrics.json"
}

on_exit() {
    status=$?
    if [ "$status" -ne 0 ]; then
        clear_results
    fi
}
trap on_exit EXIT
mkdir -p -- "$reward_dir"
clear_results

# The Python verifier distinguishes candidate outcomes from infrastructure errors.
python3 "${SCV_TESTS_DIR:-/tests}/test_outputs.py"
if [ ! -s "$reward_path" ]; then
    echo "Verifier exited successfully without a reward" >&2
    exit 1
fi
