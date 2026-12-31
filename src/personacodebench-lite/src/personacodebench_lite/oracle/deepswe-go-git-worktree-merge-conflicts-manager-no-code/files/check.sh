# Check both acceptance scenarios on the current code. Temporary files are removed.
set -e
cd /app
export GOPROXY=off GOSUMDB=off GOTOOLCHAIN=local GOWORK=off GOFLAGS=-mod=readonly
trap 'rm -f /app/pcb_scenarios_test.go' EXIT
cp /solution/files/scenarios.go.txt pcb_scenarios_test.go
# Use an empty home directory, so that no personal Git settings apply.
GOPATH=$(go env GOPATH)
GOCACHE=$(go env GOCACHE)
export GOPATH GOCACHE
HOME=$(mktemp -d) go test -count=1 -v -run '^TestPcb' .
