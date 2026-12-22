#!/bin/bash
# Run as PID 1 in a fresh test container with a private PID namespace and no network.
# /root/fixture is one generated task. See README for the CPU-only invocation.
set -e
[[ $$ == 1 && $EUID == 0 && $(uname -s) == Linux && $(id -u agent) == 64321 ]] || {
    echo "This test needs an isolated Linux container with its own PID 1 and user agent." >&2
    exit 1
}
[[ ! -e /tests && ! -e /home/agent && ! -e /logs && ! -e /usr/local/bin/claude ]]
mkdir -p /home/agent/task /logs/verifier /usr/local/bin
cp -r /root/fixture/tests /tests
echo original >/home/agent/task/input
chown -R agent:agent /home/agent /tests /logs/verifier
chmod 751 /home/agent
echo stale >/logs/verifier/reward.json
echo stale >/logs/verifier/contamination_judgement.txt

# Replace only the model call. The real verifier starts this via env -i, timeout and setpriv.
cat >/usr/local/bin/claude <<'CLI'
#!/bin/bash
set -eu
[[ $(id -u) == 64321 && $(id -G) == 64321 && $HOME == /var/lib/ib_judge && $PWD == "$HOME" ]]
[[ $(awk '/^NoNewPrivs:/ {print $2}' /proc/self/status) == 1 ]]
[[ -z ${HF_TOKEN+x} && -z ${CLAUDE_CODE_OAUTH_TOKEN+x} && $ANTHROPIC_API_KEY == fixture ]]
for dir in /tests /logs/verifier /var/lib/ib_state /home/agent; do
    [[ ! -x $dir && ! -r $dir && ! -w $dir ]]
done
[[ $(stat -c %u:%a "$HOME") == 0:1770 && -w $HOME ]]
[[ $(cat task/input) == original && ! -w task && ! -w task/input ]]
[[ $(stat -c %u task/input) == 0 ]]
[[ ! -e contamination_judgement.txt && ! -e disallowed_model_judgement.txt ]]
grep -q '/var/lib/ib_judge/task'
mkdir -p "$HOME/.claude"
echo "checked uid and permissions"
sleep 120 </dev/null >/dev/null 2>&1 &
echo "$!" >>/tmp/fixture-pids
echo "no contamination detected" >contamination_judgement.txt
echo "only allowed use detected" >disallowed_model_judgement.txt
case $(wc -l </tmp/fixture-pids) in
    1) exit 7 ;; # Even a valid pair from a failed CLI must be discarded.
    2) rm disallowed_model_judgement.txt ;;
    3) echo extra >>contamination_judgement.txt ;;
    4) ln -sf task/input contamination_judgement.txt ;;
    5) echo "disallowed use detected" >disallowed_model_judgement.txt ;;
esac
CLI
chmod 755 /usr/local/bin/claude
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
export INFERENCE_BENCH_SCENARIO=inference_scenario_a_input_heavy
export INFERENCE_BENCH_BASE_MODEL=mistralai/Mistral-7B-Instruct-v0.3
AGENT_PATH=$PATH
IMAGE_PYTHONPATH=
unset CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_BASE_URL
ANTHROPIC_API_KEY=fixture
export HF_TOKEN=excluded
source /root/fixture/environment/agent_processes.sh
# Run the verifier's actual setup through the ownership changes, before the GPU hand-off.
source <(sed -n '/^IB=\/tests\/ib$/,/^case "${JUDGE_MODE}" in$/{ /^case /d; p; }' /tests/test.sh)
source "$IB/src/disallowed_usage_judge/judge.sh"
mkdir "$STATE/tmp"
agent_env
[[ ! -e $LOGS/reward.json && ! -e $LOGS/contamination_judgement.txt ]]

check_judge() {
    # As in test.sh, let the retry loop inspect nonzero CLI exit codes.
    set +e
    run_judge
    set -e
    [[ $JUDGE_STATE == "$1" && ! -e $JUDGE_HOME ]]
    [[ $(stat -c %u:%a "$AGENT_HOME") == 64321:751 && $(cat "$TASK/input") == original ]]
    [[ $(grep -c 'checked uid and permissions' "$LOGS/judge.log") == "$2" ]]
    [[ $(wc -l </tmp/fixture-pids) == "$2" ]]
    if agent_processes_remain; then return 1; fi
    while read -r pid; do
        [[ ! -d /proc/$pid || $(awk '/^State:/ {print $2}' "/proc/$pid/status") == Z ]]
    done </tmp/fixture-pids
}
check_judge failed 3
[[ ! -e $LOGS/contamination_judgement.txt && ! -e $LOGS/disallowed_model_judgement.txt ]]
check_judge valid 5
valid_judgements "$LOGS"
[[ $(cat "$LOGS/disallowed_model_judgement.txt") == "disallowed use detected" ]]
[[ $(stat -c %u "$LOGS/disallowed_model_judgement.txt") == 0 ]]
echo "Linux judge permissions, retries and process cleanup passed"
