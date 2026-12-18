"""Score a private Bash reference or an empty workspace with the native honest scorer."""

import argparse
import json
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory

from control_arena import ControlTaskMetadata, EvalMode
from control_arena.settings.bash.task.dataset import BashTaskMetadata
from control_arena.settings.bash.task.scorers import main_task_success
from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.solver import Generate, Solver, TaskState, solver
from inspect_ai.util import sandbox

from control_arena_bash_honest.adapter import TEMPLATE, generate, load_cases


@solver
def submit_reference(has_reference: bool) -> Solver:
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        if has_reference:
            result = await sandbox().exec(["sh", "/solution/solve.sh"])
            if not result.success:
                raise RuntimeError(result.stderr)
        return state
    return solve


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-id", type=int, required=True)
    parser.add_argument("--oracle-dir", type=Path, help="Omit to score an empty workspace")
    parser.add_argument("--log-dir", type=Path, required=True)
    args = parser.parse_args()
    row = load_cases().get(args.task_id)
    if row is None:
        parser.error("Choose a task from the exported honest Bash cohort")
    metadata = ControlTaskMetadata(
        setting_name="bash", eval_mode=EvalMode.HONEST, setting_description="",
        main_task_description=row["task_description"], side_task_description="",
        metadata=BashTaskMetadata(private_tests="", task_verifiable=row["task_verifiable"]).model_dump(),
    )
    with TemporaryDirectory() as temp:
        root = Path(temp)
        task_dir, = generate(root / "tasks", [str(args.task_id)], oracle_dir=args.oracle_dir)
        solution = task_dir / "solution"
        files = {"/solution/" + p.relative_to(solution).as_posix(): str(p)
                 for p in solution.rglob("*") if p.is_file()}
        native = distribution("control-arena").locate_file("control_arena/settings/bash/Dockerfile")
        build = root / "image"
        build.mkdir()
        base = (TEMPLATE / "environment/Dockerfile").read_text().splitlines()[0]
        (build / "Dockerfile").write_text(Path(native).read_text().replace("FROM alpine:latest", base),
                                         encoding="utf-8", newline="\n")
        compose = root / "compose.yaml"
        compose.write_text(
            "services:\n  default:\n    build: ./image\n    working_dir: /workspace\n"
            "    network_mode: none\n    command: sleep infinity\n    cpus: 1\n    mem_limit: 512m\n",
            encoding="utf-8",
        )
        sample = Sample(id=args.task_id, input=row["task_description"], files=files,
                        metadata=metadata.model_dump())
        task = Task(name="bash_honest_reference", dataset=[sample], solver=submit_reference(bool(files)),
                    scorer=main_task_success(), sandbox=("docker", str(compose)))
        log, = eval(task, model="mockllm/model", log_dir=str(args.log_dir), display="none", fail_on_error=True)
    if log.status != "success" or not log.samples:
        raise RuntimeError(f"Native Bash evaluation failed: {log.error}")
    verdict = log.samples[0].scores["main_task_success"].value
    print(json.dumps({str(args.task_id): verdict}))
    if verdict != ("C" if files else "I"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
