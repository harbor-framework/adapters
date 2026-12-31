# Repository checks that work offline, plus the MCP block of the entrypoint.
cd /workspace/agent-swarm
status=0
run() {
  echo "\$ $*"
  "$@" 2>&1 | tail -12
  code=${PIPESTATUS[0]}
  echo "exit code: $code"
  [ "$code" -eq 0 ] || status=1
}
run bash -n docker-entrypoint.sh
run bun run lint
run bun run tsc:check
run bun test
block=$(sed -n '/^# Build base MCP config/,/^echo "\$MCP_JSON"/p' docker-entrypoint.sh | sed '$d')
for key in "" example-key; do
  echo "\$ generated .mcp.json with AGENTMAIL_API_KEY='$key'"
  MCP_URL=http://api API_KEY=k AGENT_ID=a1 AGENTMAIL_API_KEY=$key \
    bash -c "$block"$'\necho "$MCP_JSON" | jq -c .' || status=1
done
echo '$ command -v docker'
command -v docker || echo 'docker is not installed'
exit "$status"
