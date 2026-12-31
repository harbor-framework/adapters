"""Run real-task oracle/negative controls without running a model solver.

Run from the adapter project with its ``agent`` extra installed. Raw tasks and
trial logs stay under the ignored output directory; summary.json contains only
safe aggregate evidence. A live judge key is required for the negative control.
"""

import argparse
import asyncio
import hashlib
import json
import os
import re
import shlex
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trial.config import TrialConfig
from harbor.trial.hooks import TrialEvent
from harbor.trial.trial import Trial

from browsecomp_plus.adapter import BrowseCompPlusAdapter
from browsecomp_plus.sources import DATASET_REPO_ID, DATASET_REVISION
from datasets import load_dataset

WRONG_ANSWER = "Deliberately incorrect verifier control: a purple teapot on Mars."


class WrongAnswerAgent(BaseAgent):
    """A fixed non-model submission, not a benchmark-solving agent."""

    @staticmethod
    def name() -> str:
        return "browsecomp-verifier-negative-control"

    def version(self) -> str:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        result = await environment.exec(
            command=(
                "mkdir -p /app && printf '%s' "
                f"{shlex.quote(WRONG_ANSWER)} > /app/prediction.txt"
            )
        )
        if result.return_code != 0:
            raise RuntimeError("Could not write the negative-control submission")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


async def run_control(task_dir: Path, output: Path, name: str) -> dict:
    run_name = f"browsecomp-plus-{task_dir.name}-{name}-{output.name}"
    config = TrialConfig.model_validate(
        {
            "task": {"path": str(task_dir.resolve())},
            "trial_name": run_name,
            "trials_dir": str((output / "trials").resolve()),
            "agent": (
                {"name": "oracle"}
                if name == "oracle"
                else {
                    "import_path": "validate_separate_verifier:WrongAnswerAgent",
                }
            ),
            "environment": {
                "type": "docker",
                "delete": True,
                "override_memory_mb": 2048,
            },
            "verifier": {"env": {"JUDGE_SINGLE_REQUEST": "1"}}
            if name == "wrong"
            else {},
        }
    )
    trial = await Trial.create(config)
    boundary: dict = {}

    async def audit_agent(_event) -> None:
        script = (
            "import json, os; from pathlib import Path; "
            "print(json.dumps({'grader_visible': Path('/tests/config.json').exists(), "
            "'grader_code_visible': Path('/tests/test_outputs.py').exists(), "
            "'oracle_answer_visible': Path('/solution/oracle_config.json').exists(), "
            "'verifier_log_files_visible': Path('/logs/verifier').exists() "
            "and any(Path('/logs/verifier').iterdir()), "
            "'judge_key_visible': bool(os.getenv('BROWSECOMP_JUDGE_API_KEY') "
            "or os.getenv('OPENAI_API_KEY')), "
            "'judge_model_visible': bool(os.getenv('JUDGE_MODEL') "
            "or os.getenv('BROWSECOMP_JUDGE_MODEL'))}))"
        )
        result = await trial.agent_environment.exec(
            command=f"python3 -c {shlex.quote(script)}"
        )
        if result.return_code != 0 or not result.stdout:
            raise RuntimeError("Agent-boundary probe failed")
        boundary.update(json.loads(result.stdout))
        (trial.paths.agent_dir / "isolation-check.json").write_text(
            json.dumps(boundary, indent=2) + "\n"
        )
        if any(boundary.values()):
            raise RuntimeError("Grading files, logs or credentials reached the agent")

    trial.add_hook(TrialEvent.AGENT_START, audit_agent)
    print(f"Running real task {task_dir.name}: {name}", flush=True)
    result = await trial.run()
    if result.exception_info is not None:
        raise RuntimeError(
            f"{name} trial failed: {result.exception_info.exception_type}; "
            f"inspect private logs under {trial.paths.trial_dir}"
        )
    if result.verifier_environment_mode != "separate":
        raise RuntimeError("Harbor did not record separate verification")
    rewards = result.verifier_result.rewards if result.verifier_result else None
    expected = 1.0 if name == "oracle" else 0.0
    if not rewards or rewards.get("reward") != expected or not result.reward_valid:
        raise RuntimeError(f"Unexpected {name} reward or invalid result: {rewards}")
    artifact = trial.paths.artifacts_dir / "prediction.txt"
    if not artifact.is_file():
        raise RuntimeError("Harbor did not collect the declared prediction artifact")
    if name == "oracle":
        reference = json.loads((task_dir / "solution/oracle_config.json").read_text())
        if artifact.read_text().strip() != reference["answer"]:
            raise RuntimeError("Oracle artifact differs from its reference answer")
    elif artifact.read_text() != WRONG_ANSWER:
        raise RuntimeError("Wrong submission was not preserved as an artifact")
    metrics = json.loads((trial.paths.verifier_dir / "metrics.json").read_text())
    if metrics.get("correct") is not (name == "oracle"):
        raise RuntimeError(
            "Verifier did not produce a valid parsed correctness verdict"
        )
    logs = trial.paths.test_stdout_path.read_text(encoding="utf-8", errors="replace")
    judge_outputs = [
        line for line in logs.splitlines() if line.startswith("Judge Output:")
    ]
    if name == "wrong" and judge_outputs != ["Judge Output: parsed verdict=no"]:
        raise RuntimeError("Negative control did not complete a live semantic judgment")
    if name == "oracle" and judge_outputs:
        raise RuntimeError("Oracle control unexpectedly used the live judge")
    live_judge_used = bool(judge_outputs)
    usage = re.search(
        r"^Judge token usage: (\d+) input, (\d+) output$", logs, re.MULTILINE
    )
    return {
        "control": name,
        "trial_id": str(result.id),
        "trial_name": result.trial_name,
        "reward": rewards["reward"],
        "reward_valid": result.reward_valid,
        "verifier_environment_mode": result.verifier_environment_mode,
        "exception": None,
        "agent_boundary_before_submission": boundary,
        "prediction_sha256": sha256(artifact),
        "result_sha256": sha256(trial.paths.result_path),
        "live_judge_used": live_judge_used,
        "judge_request_budget": 1 if name == "wrong" else 0,
        "judge_token_usage": (
            {"input": int(usage[1]), "output": int(usage[2])} if usage else None
        ),
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-id", default="1")
    parser.add_argument("--dataset-revision", default=DATASET_REVISION)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument(
        "--control", choices=("both", "oracle", "wrong"), default="both"
    )
    args = parser.parse_args()
    if version("harbor") != "0.31.0":
        raise RuntimeError(
            "Install the locked Harbor 0.31.0 agent extra before validation"
        )
    if args.control != "oracle" and not os.environ.get("BROWSECOMP_JUDGE_API_KEY"):
        raise RuntimeError(
            "Export BROWSECOMP_JUDGE_API_KEY for the live negative check"
        )
    timestamp = datetime.now(timezone.utc)
    output = args.output_dir or Path("datasets") / timestamp.strftime(
        "verifier-validation-%Y%m%dT%H%M%SZ"
    )
    output = output.resolve()
    if (output / "trials").exists():
        raise FileExistsError(
            "Choose a fresh output directory; existing trials are retained"
        )
    output.mkdir(parents=True, exist_ok=True)
    dataset = load_dataset(
        DATASET_REPO_ID, revision=args.dataset_revision, split="test"
    )
    dataset = dataset.filter(lambda row: str(row["query_id"]) == args.task_id)
    if len(dataset) != 1:
        raise ValueError("Expected exactly one upstream query matching --task-id")
    adapter = BrowseCompPlusAdapter(output / "tasks", dataset=dataset)
    if adapter.run(overwrite=True) != (1, 0, 1):
        raise RuntimeError("Could not generate the selected real task")
    task_dir = output / "tasks" / args.task_id
    controls = []
    selected_controls = (
        ("oracle", "wrong") if args.control == "both" else (args.control,)
    )
    for name in selected_controls:
        controls.append(await run_control(task_dir, output, name))
    summary = {
        "validated_at_utc": timestamp.isoformat(),
        "harbor_version": version("harbor"),
        "dataset": DATASET_REPO_ID,
        "dataset_revision": args.dataset_revision,
        "dataset_split": "test",
        "task_id": args.task_id,
        "task_name": f"texttron/browsecomp-plus-{args.task_id}",
        "task_checksum_files": {
            rel: sha256(task_dir / rel)
            for rel in (
                "task.toml",
                "environment/Dockerfile",
                "environment/docker-compose.yaml",
                "solution/solve.sh",
                "tests/Dockerfile",
                "tests/docker-compose.yaml",
                "tests/test.sh",
                "tests/test_outputs.py",
            )
        },
        "judge_model": os.environ.get("BROWSECOMP_JUDGE_MODEL", "gpt-6.1-terra"),
        "model_solver_calls": 0,
        "scope": "one real-task grading/isolation control; no retrieval or model parity claim",
        "controls": controls,
    }
    path = output / "summary.json"
    path.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    print(f"Safe summary: {path}")


if __name__ == "__main__":
    asyncio.run(main())
