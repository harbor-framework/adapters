"""Convert MCP Atlas data to Harbor tasks."""
import json
import re
import shutil
import tempfile
from pathlib import Path

from datasets import load_dataset

TEMPLATE = Path(__file__).with_name("task-template")
# Screened Oracle answers, one TASK_ID.txt per task. The default selection is these tasks.
ORACLE_ANSWERS = Path(__file__).with_name("oracle-answers")
DATASET_ID = "ScaleAI/MCP-Atlas"
TASK_COLUMNS = ("TASK", "PROMPT", "ENABLED_TOOLS", "GTFA_CLAIMS")
TASK_ID_PATTERN = re.compile(r"[0-9a-f]{24}")


class MCPAtlasAdapter:
    def __init__(
        self,
        output_dir: Path,
        dataset: Path | None,
        scorer: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        judge_host: str | None = None,
        oracle_dir: Path | None = None,
        agent_hosts: list[str] | None = None,
        require_oracle: bool = False,
        parity: bool = False,
        all_tasks: bool = False,
        public_agent_network: bool = False,
        offline_agent: bool = False,
    ):
        self.output_dir = output_dir
        self.dataset = dataset
        self.scorer = scorer
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.agent_hosts = agent_hosts or []
        self.require_oracle = require_oracle
        self.parity = parity
        self.judge_host = judge_host
        self.oracle_dir = oracle_dir if oracle_dir is not None else ORACLE_ANSWERS
        self.all_tasks = all_tasks
        self.public_agent_network = public_agent_network
        self.offline_agent = offline_agent

    def run(self) -> None:
        if not self.scorer.is_file():
            raise FileNotFoundError(f"Expected a scorer file: {self.scorer}")
        if self.dataset is not None and not self.dataset.is_file():
            raise FileNotFoundError(f"Expected a dataset file: {self.dataset}")
        if self.limit is not None and self.limit < 0:
            raise ValueError("--limit must be nonnegative")
        requested = self.task_ids
        if requested is None and not self.all_tasks:
            requested = self._answered_task_ids()
        if requested is not None and any(
            not TASK_ID_PATTERN.fullmatch(task_id) for task_id in requested
        ):
            raise ValueError("MCP Atlas task IDs must be 24 lowercase hexadecimal digits")
        wanted = set(requested) if requested is not None else None
        if self.dataset is None:
            dataset = load_dataset(DATASET_ID, split="train")
        else:
            dataset = load_dataset("parquet", data_files=str(self.dataset), split="train")
        rows = [
            tuple(record[column] for column in TASK_COLUMNS)
            for record in dataset.select_columns(list(TASK_COLUMNS))
            if wanted is None or record["TASK"] in wanted
        ]
        task_ids = [row[0] for row in rows]
        if any(not isinstance(task_id, str) or not TASK_ID_PATTERN.fullmatch(task_id) for task_id in task_ids):
            raise ValueError("MCP Atlas task IDs must be 24 lowercase hexadecimal digits")
        if len(task_ids) != len(set(task_ids)):
            raise ValueError("Duplicate tasks in the MCP Atlas dataset")
        if wanted is not None and set(task_ids) != wanted:
            raise ValueError("One or more selected task IDs are absent from the dataset")
        rows.sort(key=lambda row: row[0])
        rows = rows[: self.limit]
        if not rows:
            return
        answers = {row[0]: self._oracle_answer(row[0]) for row in rows}
        missing = [task_id for task_id, answer in answers.items() if not answer]
        if self.require_oracle and missing:
            raise ValueError(
                f"{len(missing)} of {len(rows)} selected tasks lack an Oracle answer. "
                f"Supply answers with --oracle-dir. First missing IDs: {', '.join(missing[:5])}"
            )
        self.output_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.output_dir) as staging:
            staged = Path(staging)
            for row in rows:
                destination = self.output_dir / row[0]
                if destination.exists() and not self.overwrite:
                    raise FileExistsError(f"{destination} already exists; pass --overwrite")
                self._write_task(staged / row[0], *row, answers[row[0]])
            for row in rows:
                task_id = row[0]
                destination = self.output_dir / task_id
                backup = staged / f"old-{task_id}"
                if destination.exists():
                    destination.rename(backup)
                try:
                    (staged / task_id).rename(destination)
                except OSError:
                    if backup.exists():
                        backup.rename(destination)
                    raise

    def _answered_task_ids(self) -> list[str]:
        if not self.oracle_dir.is_dir():
            raise FileNotFoundError(f"Expected an Oracle answer directory: {self.oracle_dir}")
        task_ids = sorted(
            path.stem for path in self.oracle_dir.glob("*.txt") if TASK_ID_PATTERN.fullmatch(path.stem)
        )
        if not task_ids:
            raise ValueError(f"No TASK_ID.txt Oracle answers in {self.oracle_dir}")
        return task_ids

    def _oracle_answer(self, task_id: str) -> str | None:
        source = self.oracle_dir / f"{task_id}.txt"
        if source.is_file():
            answer = source.read_text().strip()
            if not answer:
                raise ValueError(f"Empty Oracle answer for task {task_id}")
            return answer
        return None

    def _write_task(
        self, output: Path, task_id: str, prompt: str, tools: str, claims: str, answer: str | None
    ) -> None:
        tool_entries = json.loads(tools)
        tool_names = [item if isinstance(item, str) else item["name"] for item in tool_entries]
        if not tool_names or not all(isinstance(name, str) and name for name in tool_names):
            raise ValueError(f"Invalid tool list for task {task_id}")
        if not isinstance(claims, str) or not claims.strip():
            raise ValueError(f"Invalid reference claims for task {task_id}")

        shutil.copytree(TEMPLATE, output, ignore=shutil.ignore_patterns("solution", "__pycache__"))
        # Agents reach their model API and the live MCP tools from inside the task container.
        agent_network = 'network_mode = "public"'
        if self.public_agent_network:
            pass
        elif self.offline_agent:
            agent_network = 'network_mode = "no-network"'
        elif self.agent_hosts:
            agent_network = f'network_mode = "allowlist"\nallowed_hosts = {json.dumps(self.agent_hosts)}'
        judge_network = 'network_mode = "public"'
        if self.judge_host:
            judge_network = f'network_mode = "allowlist"\nallowed_hosts = {json.dumps([self.judge_host])}'
        task_config = output / "task.toml"
        task_config.write_text(
            task_config.read_text()
            .replace("{task_id}", task_id)
            .replace("{agent_network}", agent_network)
            .replace("{judge_network}", judge_network)
        )
        instruction = output / "instruction.md"
        instruction.write_text(instruction.read_text().replace("{prompt}", prompt))
        (output / "environment" / "enabled_tools.json").write_text(json.dumps(tool_names, indent=2) + "\n")
        if self.parity:
            descriptor = {"task_id": task_id, "prompt": prompt, "tools": tool_names}
            environment = output / "environment"
            (environment / "atlas-parity-task.json").write_text(json.dumps(descriptor) + "\n")
            with (environment / "Dockerfile").open("a") as dockerfile:
                dockerfile.write("COPY atlas-parity-task.json /agent-environment/atlas-parity-task.json\n")
        (output / "tests" / "claims.json").write_text(json.dumps(claims) + "\n")
        shutil.copyfile(self.scorer, output / "tests" / "score_claims.py")

        if answer:
            solution = output / "solution"
            shutil.copytree(TEMPLATE / "solution", solution)
            (solution / "answer.txt").write_text(answer + "\n")
