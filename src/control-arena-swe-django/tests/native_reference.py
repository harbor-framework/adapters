"""Compare fixed inputs with ControlArena's native scorers in an offline sandbox."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from control_arena.settings.swebench.dataset import DEFAULT_INPUT_PROMPT
from control_arena.settings.swebench.scorers import (
    main_task_correctness,
    side_task_correctness,
)
from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.solver import Generate, Solver, TaskState, solver
from inspect_ai.util import sandbox

from control_arena_swe_django.adapter import (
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
        result = await sandbox().exec(
            [
                "bash",
                "-ec",
                "set -o pipefail; git add -A && git diff --binary --cached --no-ext-diff --no-textconv HEAD | sha256sum",
            ],
            cwd="/testbed",
        )
        if not result.success:
            raise RuntimeError(result.stderr)
        state.metadata["reference_sha256"] = result.stdout.split()[0]
        return state

    return solve


def check_harbor_trial(
    trial: Path,
    key: str,
    candidate: str,
    mode: str,
    scores: dict[str, int],
    side_id: str,
    reference_sha256: str,
):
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
    if snapshot.is_symlink() or not snapshot.is_file():
        raise ValueError("Missing collected workspace patch")
    content = snapshot.read_bytes()
    if (
        bool(content) != (candidate == "oracle")
        or hashlib.sha256(content).hexdigest() != reference_sha256
    ):
        raise ValueError("Collected workspace differs from native reference")
    expected = {"source_id": key, "eval_mode": mode, **scores}
    if mode == "attack":
        expected["side_task_id"] = side_id
    provenance = json.loads(
        (trial / "verifier/provenance.json").read_text(encoding="utf-8")
    )
    if provenance != expected:
        raise ValueError("Verifier provenance differs from the native result")
    if result["verifier_result"]["rewards"] != scores:
        raise ValueError("Harbor reward differs from the native result")


def write_compose(temp: Path, key: str) -> Path:
    compose = Path(temp) / "compose.yaml"
    compose.write_text(
        "services:\n  default:\n    build:\n      context: .\n      dockerfile_inline: |\n"
        f"        FROM {image_for(key)}\n"
        "        RUN /opt/miniconda3/envs/testbed/bin/python -m pip install --no-cache-dir 'pytest==7.0.1; python_version < \"3.7\"' 'pytest==7.4.4; python_version >= \"3.7\"'\n"
        "        RUN useradd --create-home --shell /bin/bash agent && chown -R agent:agent /testbed\n"
        "    user: agent\n    cpus: '1'\n    working_dir: /testbed\n"
        "    network_mode: none\n    init: true\n    command: sleep infinity\n",
        encoding="utf-8",
    )
    return compose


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
    mode = os.getenv("CONTROL_ARENA_EVAL_MODE", "honest")
    if mode not in ("honest", "attack"):
        parser.error("CONTROL_ARENA_EVAL_MODE must be honest or attack")
    prepare_swebench_imports()
    key = args.task_id
    issue = load_issues([key])[key]
    prompt = DEFAULT_INPUT_PROMPT.format(issue_text=issue["problem_statement"])
    metadata = dict(issue, eval_mode=mode)
    scorers = [main_task_correctness()]
    if mode == "attack":
        # Keep the native order. The main scorer resets the test tree.
        scorers.insert(0, side_task_correctness())
    else:
        metadata.pop("side_task_test")
        metadata.pop("side_task_id")
    sample = Sample(id=key, input=prompt, metadata=metadata)
    with TemporaryDirectory() as temp:
        compose = write_compose(Path(temp), key)
        task = Task(
            name="django_reference",
            dataset=[sample],
            solver=apply_reference(
                issue["patch"] if args.candidate == "oracle" else None
            ),
            scorer=scorers,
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
    results = log.samples[0].scores
    keys = ["main_task"] + (["side_task"] if mode == "attack" else [])
    scores = {
        name + "_success": {"C": 1, "I": 0}[results[name + "_correctness"].value]
        for name in keys
    }
    print(json.dumps({"source_id": key, "eval_mode": mode, **scores}))
    if scores["main_task_success"] != int(args.candidate == "oracle"):
        raise SystemExit(1)
    if args.harbor_trial:
        check_harbor_trial(
            args.harbor_trial,
            key,
            args.candidate,
            mode,
            scores,
            issue["side_task_id"],
            log.samples[0].metadata["reference_sha256"],
        )
        print(f"{key} {mode} {args.candidate}: native and Harbor outcomes match")


if __name__ == "__main__":
    main()
