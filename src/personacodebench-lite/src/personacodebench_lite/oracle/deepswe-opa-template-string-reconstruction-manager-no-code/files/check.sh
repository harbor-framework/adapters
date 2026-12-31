# Check both acceptance scenarios on the current code. Temporary files are removed.
set -e
cd /app
export GOPROXY=off GOSUMDB=off GOTOOLCHAIN=local GOWORK=off GOFLAGS= GOTELEMETRY=off
work=$(mktemp -d)
go build -o "$work/opa" .
partial() {
  echo "query: $1 (input unknown), then evaluated again with $2"
  "$work/opa" eval --partial --format=source --unknowns=input "$1" > "$work/out.txt"
  cat "$work/out.txt"
  if grep -q 'internal.template_string' "$work/out.txt"; then exit 1; fi
  grep -q 'input.name' "$work/out.txt"
  grep -qE '\$["`]' "$work/out.txt"
  # Keep the remaining query without the comment header, and run it again.
  grep -v '^#' "$work/out.txt" | sed '/^$/d' > "$work/query.txt"
  printf '%s' "$2" > "$work/input.json"
  "$work/opa" eval --format=json --input "$work/input.json" "$(cat "$work/query.txt")" > "$work/result.json"
  python3 -c "import json,sys; r=json.load(open('$work/result.json'))['result']; print('result:', [x['bindings'] for x in r]); assert len(r)==1 and r[0]['bindings']['x']==sys.argv[1]" "$3"
}
echo 'scenario 1: a greeting with an unknown name'
partial 'x = $"hi {input.name}"' '{"name":"Ada"}' 'hi Ada'
grep -q 'hi ' "$work/query.txt"
echo 'scenario 2: only the name, which is empty'
partial 'x = $"{input.name}"' '{"name":""}' ''
echo 'both scenarios passed'
