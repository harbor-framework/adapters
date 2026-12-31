# Check both acceptance scenarios on the current code. Temporary files are removed.
set -e
cd /app
export GOPROXY=off GOSUMDB=off GOTOOLCHAIN=local GOWORK=off GOFLAGS=-mod=readonly
work=$(mktemp -d)
go build -o "$work/go-critic" ./cmd/go-critic
mkdir "$work/core" "$work/boundary"
printf 'module fixture\n\ngo 1.24\n' | tee "$work/core/go.mod" > "$work/boundary/go.mod"
printf 'package fixture\n\nfunc Present() {}\n\n// Documented refers to [Present] and [Absent].\nfunc Documented() {}\n' > "$work/core/case.go"
printf 'package fixture\n\n// Documented mentions [Missing Name] and [Missing-Name].\nfunc Documented() {}\n' > "$work/boundary/case.go"
lint() {
  cd "$work/$1"
  "$work/go-critic" check -enable=brokenDocLink ./... > "$work/out.txt" 2>&1 && code=0 || code=$?
  cat "$work/out.txt"
  echo "$1: exit code $code, $(grep -c brokenDocLink "$work/out.txt") problem(s) reported"
}
lint core
[ "$(grep -c brokenDocLink "$work/out.txt")" -eq 1 ]
grep -F 'case.go:6:1: brokenDocLink: [Absent]: unknown symbol "Absent" in current package' "$work/out.txt" > /dev/null
lint boundary
[ "$code" -eq 0 ]
[ ! -s "$work/out.txt" ]
echo 'both scenarios passed'
