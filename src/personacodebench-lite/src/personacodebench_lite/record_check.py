"""Run the oracle's focused check and add the real result to its session.

Copied into ``solution/``. It runs on the task image's own Python, so it uses
the standard library only and avoids newer syntax.
"""

import hashlib
import json
import os
import subprocess
import sys

COLLECT = "/solution/collect.py"


def snapshot():
    """Identify the current code as SWE-Together's controller does."""
    artifacts = json.loads(subprocess.check_output([sys.executable, COLLECT]))
    text = json.dumps(artifacts, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


with open("/solution/check.sh", encoding="utf-8") as handle:
    script = handle.read()
with open("/solution/session.json", encoding="utf-8") as handle:
    session = json.load(handle)
together = os.path.isfile(COLLECT)
before = snapshot() if together else None
process = subprocess.run(
    ["bash", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT
)
output = process.stdout.decode("utf-8", errors="replace")
print(output)
if process.returncode:
    sys.exit("the focused check failed with exit code %d" % process.returncode)
if together:
    record = {
        "ref": "host-command-0",
        "command": script,
        "returncode": process.returncode,
        "timed_out": False,
        "snapshot_sha256": before if snapshot() == before else None,
        "text": "command: %s\nreturncode: 0\n%s" % (script, output[-14000:]),
        "stdout": output[-14000:],
        "trusted_source": "host_harbor_exec",
    }
else:
    record = {
        "turn": 1,
        "index": 1,
        "command": script,
        "exit_code": process.returncode,
        "stdout": output,
        "output_capture": "full-host-output-v1",
        "snapshot_after_turn": "harbor-final",
    }
session["command_records"].append(record)
with open("/logs/artifacts/pcb-session.json", "w", encoding="utf-8") as handle:
    json.dump(session, handle, ensure_ascii=False, indent=2)
