"""Export a task's persona requirements exactly as the upstream loader builds them.

Run as a subprocess: the upstream runtime uses top-level module names and binds
its data paths at import time, so each task needs a fresh interpreter.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace


def shell_requirements(root: Path) -> list[dict]:
    portable = root / "portable"
    runtime = portable / "runtime-v3"
    os.environ["PCB_PERSONA_FILE"] = str(portable / "personas.json")
    sys.path[:0] = [str(runtime / "runner"), str(runtime)]
    import registry

    case = json.loads((portable / "release-manifest.json").read_text())["cases"][0]
    binding = json.loads((portable / case["binding_path"]).read_text())
    task = SimpleNamespace(
        task_id=case["instance_id"],
        row_index_zero=case["row_index_zero"],
        public_contract=binding["public_contract"],
    )
    candidates = registry.build_candidates(
        task, case["persona_id"], data_version=case["data_version"]
    )
    entries = [candidate.to_entry() for candidate in candidates]
    expected = [item["requirement_id"] for item in binding["requirements"]]
    if [entry.id for entry in entries] != expected:
        raise ValueError("upstream loader did not return every persona requirement")
    return [
        {
            "id": entry.id,
            "ref": entry.ref,
            "template_id": entry.template_id,
            "statement": entry.statement,
            "checker": entry.checker,
            "source": entry.source,
            "schedule": entry.schedule,
        }
        for entry in entries
    ]


if __name__ == "__main__":
    print(json.dumps(shell_requirements(Path(sys.argv[1])), ensure_ascii=False))
