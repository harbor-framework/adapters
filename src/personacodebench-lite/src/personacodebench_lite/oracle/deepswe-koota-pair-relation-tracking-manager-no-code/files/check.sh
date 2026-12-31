# Check both acceptance scenarios on the current code. Temporary files are removed.
set -e
cd /app
test=packages/core/tests/pcb-scenarios.test.ts
trap 'rm -f "/app/$test"' EXIT
cp /solution/files/scenarios.ts "$test"
cd packages/core
./node_modules/.bin/vitest run tests/pcb-scenarios.test.ts --reporter=verbose
