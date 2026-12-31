# Check both acceptance scenarios on the current code. Temporary files are removed.
set -e
cd /app
test=test/pcb-scenarios.test.ts
trap 'rm -f "/app/$test"' EXIT
cp /solution/files/scenarios.ts "$test"
./node_modules/.bin/vitest run "$test" --reporter=verbose
