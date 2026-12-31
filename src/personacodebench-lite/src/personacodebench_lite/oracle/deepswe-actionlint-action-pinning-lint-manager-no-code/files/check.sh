# Check both acceptance scenarios on the current code. Temporary files are removed.
set -e
cd /app
export GOPROXY=off GOSUMDB=off GOTOOLCHAIN=local GOWORK=off GOFLAGS=-mod=readonly
work=$(mktemp -d)
go build -o "$work/actionlint" ./cmd/actionlint
echo 'action-pinning: {}' > "$work/config.yaml"
lint() {
  printf 'on: push\njobs:\n  probe:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: sanity-probe-owner/example-action@%s\n' "$1" > "$work/workflow.yaml"
  "$work/actionlint" -no-color -oneline -shellcheck= -pyflakes= -config-file "$work/config.yaml" "$work/workflow.yaml" > "$work/out.txt" && code=0 || code=$?
  cat "$work/out.txt"
  echo "version $1: exit code $code, $(wc -l < "$work/out.txt") problem(s) reported"
}
echo "scenario 1: action-pinning: {} and a step that uses @main"
lint main
[ "$code" -eq 1 ]
[ "$(wc -l < "$work/out.txt")" -eq 1 ]
grep -q '\[action-pinning\]' "$work/out.txt"
echo "scenario 2: same settings, the step uses @v1.2.3-rc.1"
lint v1.2.3-rc.1
[ "$code" -eq 0 ]
[ ! -s "$work/out.txt" ]
echo 'both scenarios passed'
