# Check both acceptance scenarios on the current code. Temporary files are removed.
set -e
cd /app
export GOPROXY=off GOSUMDB=off GOTOOLCHAIN=local GOWORK=off
trap 'rm -f /app/pcb_scenarios_test.go' EXIT
cp /solution/files/scenarios.go.txt pcb_scenarios_test.go
go test -mod=readonly -tags=analyze -count=1 -v -run '^TestPcb' .
