"""Resolve encrypted rows privately and invoke Harbor's separate verifier.

The scaffold/runtime staging contract follows Brian (@JoyboyBrian), adapters#44
at eab4f47041f7977126683d632f6fdcfd86f8765f (runtime.py). This implementation
retains #62's stable IDs and answer-file instructions; judging now follows the
official protocol with strict validation and separate infrastructure failures.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import importlib.metadata
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from harbor.models.job.config import JobConfig

from .adapter import TEMPLATE_DIR, read_scaffold_index, task_directory_name
from .answer_sources import instruction_notice, policy_metadata
from .official import OfficialRow, load_official_rows

HARBOR_VERSION = "0.28.0"
_GUARD = 'BROWSECOMP_RUNTIME = "${BROWSECOMP_USE_LAUNCHER}"\n'


def prepare_task(
    scaffold: Path, staging: Path, record: OfficialRow, *, oracle: bool = False
) -> Path:
    """Stage one question; gold is excluded from the agent build context."""
    index = read_scaffold_index(scaffold)
    if record.index != index - 1:
        raise ValueError("Official row and scaffold selector do not match")
    task = staging / task_directory_name(index)
    shutil.copytree(scaffold, task)
    config_path = task / "task.toml"
    config = config_path.read_text(encoding="utf-8")
    if _GUARD not in config:
        raise ValueError("Scaffold lacks its runtime launcher guard")
    config_path.write_text(config.replace(_GUARD, ""), encoding="utf-8")
    instruction = (TEMPLATE_DIR / "instruction.md").read_text(encoding="utf-8")
    instruction = instruction.replace("__QUESTION__", record.question)
    (task / "instruction.md").write_text(
        instruction + "\n" + instruction_notice() + "\n", encoding="utf-8"
    )
    grader = (TEMPLATE_DIR / "tests/test_outputs.py").read_text(encoding="utf-8")
    grader = grader.replace(
        "__ANSWER_B64__", base64.b64encode(record.answer.encode()).decode()
    )
    grader = grader.replace(
        "__QUESTION_LITERAL__", json.dumps(record.question, ensure_ascii=False)[1:-1]
    )
    (task / "tests/test_outputs.py").write_text(grader, encoding="utf-8")
    if oracle:
        (task / "solution/reference_answer.txt").write_bytes(record.answer.encode())
    return task


def _require_runtime() -> Path:
    try:
        installed = importlib.metadata.version("harbor")
    except importlib.metadata.PackageNotFoundError:
        raise RuntimeError(
            "Install the runtime group: uv sync --group runtime"
        ) from None
    if installed != HARBOR_VERSION:
        raise RuntimeError(f"This launcher is tested with harbor=={HARBOR_VERSION}")
    executable = Path(sys.executable).parent / "harbor"
    if not executable.is_file():
        raise RuntimeError(
            "The active Python environment has no Harbor console entry point"
        )
    return executable


async def resolve_scaffolds(config: JobConfig) -> list[tuple[Path, str | None]]:
    from harbor.job_plan import JobPlan

    tasks = await JobPlan.resolve_task_configs(config)
    downloaded = await JobPlan.cache_tasks(tasks)
    return [(downloaded[task.get_task_id()].path, task.source) for task in tasks]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="browsecomp run", description=__doc__)
    parser.add_argument("-c", "--config", type=Path, required=True)
    parser.add_argument("--csv-path", "--dataset-path", dest="csv_path", type=Path)
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args(argv)
    executable = _require_runtime()
    from dotenv import load_dotenv
    from harbor.cli.config_sources import load_config_source
    from harbor.models.job.config import JobConfig

    options = []
    if args.env_file:
        if not args.env_file.is_file():
            parser.error("The requested environment file does not exist")
        load_dotenv(args.env_file, override=True)
        options = ["--env-file", str(args.env_file.resolve())]
    raw = load_config_source(args.config)
    config = JobConfig.model_validate(raw)
    paths = asyncio.run(resolve_scaffolds(config))
    if not paths:
        parser.error("The job selects no scaffolds")
    selectors = [read_scaffold_index(path) - 1 for path, _ in paths]
    rows = {
        row.index: row for row in load_official_rows(selectors, source=args.csv_path)
    }
    oracle = any(agent.name == "oracle" for agent in config.agents)
    with TemporaryDirectory(prefix="browsecomp-private-") as directory:
        staging = Path(directory)
        tasks = []
        for position, (path, source) in enumerate(paths):
            row = rows[read_scaffold_index(path) - 1]
            task = prepare_task(path, staging / str(position), row, oracle=oracle)
            tasks.append({"path": str(task), "source": source})
        raw.update(
            datasets=[],
            tasks=tasks,
            job_name=config.job_name,
            jobs_dir=str(config.jobs_dir),
        )
        private_job = staging / "job.json"
        private_job.write_text(json.dumps(raw), encoding="utf-8")
        jobs_dir = Path(config.jobs_dir)
        jobs_dir.mkdir(parents=True, exist_ok=True)
        (jobs_dir / f"{config.job_name}.answer-source-policy.json").write_text(
            json.dumps(policy_metadata(), indent=2) + "\n", encoding="utf-8"
        )
        return subprocess.run(
            [str(executable), "run", "-c", str(private_job), *options], check=False
        ).returncode
