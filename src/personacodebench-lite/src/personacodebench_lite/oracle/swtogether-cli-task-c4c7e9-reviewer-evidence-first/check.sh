# Search for leftovers, then build, vet and test the packages that changed.
set -e
cd /workspace/repo
echo '$ grep -rnE "GenerateTrailTitle|generateTrailTitleForTrail|TrailTitleResult|trailTitle" cmd'
if grep -rnE 'GenerateTrailTitle|generateTrailTitleForTrail|TrailTitleResult|trailTitle' cmd; then
  exit 1
fi
echo 'no matches'
echo '$ go build ./cmd/entire/...'
go build ./cmd/entire/...
echo 'exit code: 0'
echo '$ go vet ./cmd/entire/cli/strategy ./cmd/entire/cli/summarize ./cmd/entire/cli/trail'
go vet ./cmd/entire/cli/strategy ./cmd/entire/cli/summarize ./cmd/entire/cli/trail
echo 'exit code: 0'
echo '$ go test ./cmd/entire/cli/summarize ./cmd/entire/cli/trail'
go test ./cmd/entire/cli/summarize ./cmd/entire/cli/trail
