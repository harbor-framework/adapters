#!/usr/bin/env bash
# Supply a licensed Linux x64 Claude Code binary. Never commit the binary.
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
context=$(mktemp -d)
trap 'rm -rf -- "$context"' EXIT
mkdir "$context/agent" "$context/verifier" "$context/verifier/wheels"
cp "${1:?Usage: build.sh /path/to/claude [wheelhouse]}" "$context/agent/claude"
(cd "$context/agent" && echo '8bc94a846d365351c589c3e249b3c15de0f4fa7b17e32b903ad137d9cfdfa2fa  claude' | sha256sum -c -)
wheels="$context/verifier/wheels"
if [[ -n ${2:-} ]]; then
    python3 - "$here/wheels.lock" "$2" "$wheels" <<'PY'
import hashlib
import shutil
import sys
from pathlib import Path

lock, source, dest = map(Path, sys.argv[1:])
missing = {line.split('sha256:')[1] for line in lock.read_text().splitlines()}
for wheel in source.glob('*.whl'):
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    if digest in missing:
        shutil.copyfile(wheel, dest / wheel.name)
        missing.remove(digest)
if missing:
    raise SystemExit(f'Missing {len(missing)} locked wheels')
PY
else
    docker run --rm -v "$here/wheels.lock:/requirements.txt:ro" -v "$wheels:/wheels" \
        "$(awk 'NR==1 {print $2}' "$here/verifier.Dockerfile")" \
        pip download --require-hashes --only-binary=:all: -r /requirements.txt -d /wheels
fi
docker build -f "$here/agent.Dockerfile" -t fso-claude:2.1.352 "$context/agent"
docker build -f "$here/verifier.Dockerfile" -t fso:judge "$context/verifier"
