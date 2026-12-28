"""Prepare private BrowseComp tasks on the runner and launch a normal Harbor job."""

from __future__ import annotations

import argparse
import asyncio
from itertools import chain
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from harbor.cli.config_sources import load_config_source
from harbor.job_plan import JobPlan
from harbor.models.job.config import JobConfig
from harbor.models.task.config import TaskConfig as TaskDefinition
from dotenv import load_dotenv

from .adapter import (
    BrowseCompAdapter,
    BrowseCompTask,
    _write_posix_text,
    read_scaffold_index,
)
from .official import QUERY_TEMPLATE

AGENTIC_INSTRUCTION = Path(__file__).with_name("agentic_instruction.md")
LEGACY_INSTRUCTION = Path("src/browsecomp/agentic_instruction.md")
REFERENCE_AGENT = "browsecomp.reference_agent:BrowseCompReferenceAgent"


def agentic_instruction_paths(job: JobConfig) -> list[str]:
    """Preserve explicit output instructions and support pre-packaging job configs."""
    paths = [
        AGENTIC_INSTRUCTION
        if path == LEGACY_INSTRUCTION and not path.exists()
        else path
        for path in job.extra_instruction_paths
    ]
    files = (path.expanduser().read_text(encoding="utf-8") for path in paths)
    if not any(
        "/app/response.txt" in text for text in chain(job.extra_instructions, files)
    ):
        paths.append(AGENTIC_INSTRUCTION)
    return [str(path) for path in paths]


def runtime_definition(task: Path) -> TaskDefinition:
    """Drop the launcher guard so the sandbox env never names the benchmark."""
    config = TaskDefinition.model_validate_toml(
        (task / "task.toml").read_text(encoding="utf-8")
    )
    config.environment.env.pop("BROWSECOMP_RUNTIME")
    return config


def prepare_task(
    scaffold: Path, staging: Path, record: BrowseCompTask, *, oracle: bool = False
) -> Path:
    """Keep the question on the runner and the answer in the verifier build context.

    Harbor builds the separate verifier from tests/ after it stops the agent.
    """
    if any(path.is_symlink() for path in scaffold.rglob("*")):
        raise ValueError(f"BrowseComp scaffolds must contain regular files: {scaffold}")
    task = staging / record.task_id
    shutil.copytree(scaffold, task)
    _write_posix_text(
        task / "instruction.md", QUERY_TEMPLATE.format(Question=record.problem)
    )
    _write_posix_text(task / "task.toml", runtime_definition(task).model_dump_toml())
    _write_posix_text(
        task / "tests/ground_truth.json",
        json.dumps(
            {
                "question": record.problem,
                "correct_answer": record.answer,
            },
            ensure_ascii=False,
        ),
    )
    if oracle:
        _write_posix_text(task / "solution/reference_answer.txt", record.answer)
    return task


async def resolve_scaffolds(config: JobConfig) -> list[tuple[Path, str | None]]:
    tasks = await JobPlan.resolve_task_configs(config)
    downloaded = await JobPlan.cache_tasks(tasks)
    return [(downloaded[task.get_task_id()].path, task.source) for task in tasks]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="browsecomp run", description=__doc__)
    parser.add_argument(
        "-c", "--config", type=Path, required=True, help="Harbor job YAML or JSON"
    )
    parser.add_argument(
        "--dataset-path", type=Path, help="Offline copy of the pinned CSV"
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        help="Credentials for registry access and the Harbor job",
    )
    args = parser.parse_args(argv)
    config = load_config_source(args.config)
    options = []
    if args.env_file:
        if not args.env_file.is_file():
            parser.error(f"Missing environment file: {args.env_file}")
        load_dotenv(args.env_file, override=True)
        options = ["--env-file", str(args.env_file)]

    job_config = JobConfig.model_validate(config)
    agents = {agent.import_path or agent.name for agent in job_config.agents}
    if agents - {"oracle", REFERENCE_AGENT}:
        # Harbor applies extra instructions to every agent in the job.
        if REFERENCE_AGENT in agents:
            parser.error(
                "Run the one-shot reference and other agents in separate jobs."
            )
        config["extra_instruction_paths"] = agentic_instruction_paths(job_config)
    paths = asyncio.run(resolve_scaffolds(job_config))
    oracle = any(agent.name == "oracle" for agent in job_config.agents)
    with TemporaryDirectory(prefix="browsecomp-run-") as temp:
        staging = Path(temp)
        adapter = BrowseCompAdapter(staging, dataset_source=args.dataset_path)
        rows = adapter.load_rows()
        tasks = []
        for position, (scaffold, source_name) in enumerate(paths):
            record = adapter.decrypt_row(rows, read_scaffold_index(scaffold))
            task = prepare_task(
                scaffold, staging / str(position), record, oracle=oracle
            )
            tasks.append({"path": str(task), "source": source_name})
        config.update(datasets=[], tasks=tasks)
        job = staging / "job.json"
        job.write_text(json.dumps(config), encoding="utf-8")
        return subprocess.run(
            ["harbor", "run", "-c", str(job), *options], check=False
        ).returncode
