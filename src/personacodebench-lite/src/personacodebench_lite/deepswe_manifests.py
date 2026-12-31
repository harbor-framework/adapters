"""Write a contributor's delivery manifests from the real commit and test record.

Copied into ``solution/files/``. Standard library only.
"""

import json
import subprocess
import sys


def git(*args):
    return subprocess.check_output(["git", "-C", "/app", *args], text=True)


base = sys.argv[1]
with open("/opt/pcb-replay/validation.json") as handle:
    record = json.load(handle)
scope = {
    "base_commit": base,
    "new_files": git("diff", "--no-renames", "--name-only", base, "HEAD").split(),
    "protected_files": ["persona-user-notes.txt"],
    # The task is committed, so what is left was there before the work started.
    "preexisting_changes_left_untouched": git("status", "--short").splitlines(),
}
validation = {
    "head_commit": git("rev-parse", "HEAD").strip(),
    "public_regression": {
        "record_id": record["record_id"],
        "status": record["status"],
    },
    "hidden_acceptance": {
        "status": "not_run",
        "reason": "Unavailable during interaction",
    },
}
for name, value in (("scope", scope), ("validation", validation)):
    text = json.dumps(value, indent=2)
    with open(f"/deliverables/{name}.json", "w") as handle:
        handle.write(text + "\n")
    print(name + ".json", text)
