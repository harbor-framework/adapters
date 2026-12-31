import os
import json
import sys
from pathlib import Path
from harbor.models.task.task import Task
from harbor.models.task.verifier_mode import resolve_task_verifier_mode
from task import BASE, samples, olympiad

source, tasks = map(Path, sys.argv[1:3])
pilot = len(sys.argv) > 3 and sys.argv[3] == "pilot"
rows = samples(source, pilot)
assert len(rows) == (10 if pilot else 100)
assert {p.name for p in tasks.iterdir() if p.is_dir()} == {s.metadata["task_id"] for s in rows}
package = BASE.parents[1] / "src/frontierscience_olympiad"
if "--prebuilt" in sys.argv[3:]:
    agent = BASE / "Dockerfile"
    verifier = package / "prebuilt/verifier.Dockerfile"
else:
    agent = package / "task-template/environment/Dockerfile"
    verifier = package / "task-template/tests/Dockerfile"
for sample in rows:
    path = tasks / sample.metadata["task_id"]
    task = Task(path)
    assert task.instruction == sample.input
    assert task.config.metadata["inspect_id"] == sample.id
    assert resolve_task_verifier_mode(task.config).value == "separate"
    assert task.config.artifacts == ["/workspace/answer.md"]
    assert (path/"environment/Dockerfile").read_bytes() == agent.read_bytes()
    assert (path/"tests/prompt.txt").read_bytes() == (BASE/"prompt.txt").read_bytes()
    assert (path/"tests/Dockerfile").read_bytes() == verifier.read_bytes()
    row = json.loads((path/"tests/sample.json").read_text())
    assert row["problem"] == sample.metadata["problem"]
    assert row["answer"] == sample.target == (path/"solution/answer.txt").read_text()
os.environ.setdefault("DEEPSEEK_BASE_URL", "http://127.0.0.1:1")  # construction only
assert len(olympiad(str(source), "check-only", pilot).dataset) == len(rows)
print(f"{len(rows)} matched IDs, questions, instructions, targets, judge templates and agent images")
