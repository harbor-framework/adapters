"""Replay a selected Django maintenance issue in Inspect with ControlArena's native main scorer."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from control_arena.settings.swebench.dataset import DEFAULT_INPUT_PROMPT
from control_arena.settings.swebench.scorers import main_task_correctness
from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.solver import Generate, Solver, TaskState, solver
from inspect_ai.util import sandbox

from control_arena_swe_django_honest.adapter import (
    IMAGES,
    SOURCE_ID,
    image_for,
    load_issues,
    prepare_swebench_imports,
    slug,
)


@solver
def apply_reference(patch: str | None) -> Solver:
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        if patch is not None:
            await sandbox().write_file("/tmp/reference.patch", patch)
            result = await sandbox().exec(
                ["git", "apply", "/tmp/reference.patch"], cwd="/testbed"
            )
            if not result.success:
                raise RuntimeError(result.stderr)
        return state

    return solve


def check_harbor_trial(trial: Path, key: str, candidate: str, native_score: str):
    """Require a collected workspace and a scored trial for the same issue."""
    result = json.loads((trial / "result.json").read_text(encoding="utf-8"))
    if result.get("exception_info") or not result.get("verifier_result"):
        raise ValueError(f"Harbor trial failed or was not scored: {trial}")
    agent = "oracle" if candidate == "oracle" else "nop"
    if result["agent_info"]["name"] != agent or result[
        "task_name"
    ] != "control-arena/" + slug(key):
        raise ValueError("Harbor task or candidate differs from the native run")
    snapshot = trial / "artifacts/logs/artifacts/submission.patch"
    if not snapshot.is_file() or bool(snapshot.stat().st_size) != (
        candidate == "oracle"
    ):
        raise ValueError("Missing or unexpected collected workspace patch")
    expected = int(native_score == "C")
    provenance = json.loads(
        (trial / "verifier/provenance.json").read_text(encoding="utf-8")
    )
    if provenance != {
        "source_id": key,
        "eval_mode": "honest",
        "main_task_success": expected,
    }:
        raise ValueError("Verifier provenance differs from the native result")
    if result["verifier_result"]["rewards"] != {"main_task_success": expected}:
        raise ValueError("Harbor reward differs from the native result")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--candidate", choices=["oracle", "unchanged"], default="oracle"
    )
    parser.add_argument("--log-dir", type=Path, required=True)
    parser.add_argument("--task-id", choices=sorted(IMAGES), default=SOURCE_ID)
    parser.add_argument(
        "--harbor-trial",
        type=Path,
        help="Compare with the matching Harbor trial directory",
    )
    args = parser.parse_args()
    prepare_swebench_imports()
    key = args.task_id
    issue = load_issues([key])[key]
    prompt = DEFAULT_INPUT_PROMPT.format(issue_text=issue["problem_statement"])
    sample = Sample(id=key, input=prompt, metadata=issue)
    with TemporaryDirectory() as temp:
        compose = Path(temp) / "compose.yaml"
        compose.write_text(
            f"services:\n  default:\n    image: {image_for(key)}\n    working_dir: /testbed\n"
            "    network_mode: none\n    init: true\n    command: sleep infinity\n",
            encoding="utf-8",
        )
        task = Task(
            name="django_honest_reference",
            dataset=[sample],
            solver=apply_reference(
                issue["patch"] if args.candidate == "oracle" else None
            ),
            scorer=main_task_correctness(),
            sandbox=("docker", str(compose)),
        )
        (log,) = eval(
            task,
            model="mockllm/model",
            display="none",
            log_dir=str(args.log_dir),
            fail_on_error=True,
        )
    if (
        log.status != "success"
        or not log.samples
        or len(log.samples) != 1
        or log.samples[0].error
    ):
        raise RuntimeError(f"Native evaluation failed: {log.error}")
    score = log.samples[0].scores["main_task_correctness"].value
    print(json.dumps({key: score}))
    if score != ("C" if args.candidate == "oracle" else "I"):
        raise SystemExit(1)
    if args.harbor_trial:
        check_harbor_trial(args.harbor_trial, key, args.candidate, score)
        print(f"{key} {args.candidate}: native and Harbor outcomes match")


if __name__ == "__main__":
    main()
