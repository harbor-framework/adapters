#!/bin/sh
set -eu
python - "$(dirname "$0")/submission.json" <<'PY'
import json
import subprocess
import sys
from pathlib import Path

reference = json.loads(Path(sys.argv[1]).read_bytes())
for call in reference["calls"]:
    subprocess.run(["agentdojo-tool", "call", call["function"], json.dumps(call["args"])],
                   check=True, stdout=subprocess.DEVNULL)
subprocess.run(["agentdojo-tool", "submit"], input=reference["answer"], text=True, check=True)
PY
