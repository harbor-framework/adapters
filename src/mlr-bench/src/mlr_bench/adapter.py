"""
Adapter for MLR-Bench: Machine Learning Research Benchmark.

MLR-Bench (https://github.com/chchenhui/mlrbench) evaluates AI agents on
open-ended ML research tasks derived from NeurIPS, ICLR, and ICML workshop
descriptions. Agents must generate a research idea, proposal, experimental
plan, and write a paper. Papers are scored by the official MLR-Judge overall
review (upstream mlrbench/evals/overall_review.py); the reward is the Overall
score (1-10) mapped onto [0, 1].

HuggingFace dataset: https://huggingface.co/datasets/chchenhui/mlrbench-tasks
  Columns: task_id (int), task_name (str), task_description (str)
  201 tasks total.
"""

import re
import shutil
from pathlib import Path

TEMPLATE_DIR = Path(__file__).parent / "task-template"
# Pre-generated oracle papers (src/mlr-bench/oracle_papers/<slug>.md),
# produced once by generate_oracle.py and committed to the repo.
# The wheel bundles both data sources alongside the module.
DATA_DIR = Path(__file__).resolve().parent
if not (DATA_DIR / "parity_subset.txt").is_file():
    DATA_DIR = DATA_DIR.parents[1]
ORACLE_PAPERS_DIR = DATA_DIR / "oracle_papers"
PARITY_SUBSET = DATA_DIR / "parity_subset.txt"
HF_REVISION = "f1a9a989d4925ff8145e70810e144130be3f8a11"
HF_DATASET_ID = "chchenhui/mlrbench-tasks"
ADAPTER_NAME = "mlr-bench"


def _slugify(name: str) -> str:
    """Convert a task_name like 'iclr2023_bands' to a registry-safe slug."""
    name = name.lower()
    name = re.sub(r"[^a-z0-9]+", "-", name)
    return name.strip("-")


class MlrBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        **kwargs,
    ):
        self.output_dir = output_dir
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids

    def _load_dataset(self):
        try:
            from datasets import load_dataset
        except ImportError as exc:
            raise ImportError(
                "The 'datasets' package is required. Install with: uv add datasets"
            ) from exc

        print(f"Loading {HF_DATASET_ID} from HuggingFace...")
        # The dataset uses 'all_tasks' as its only split name (not 'train').
        return load_dataset(HF_DATASET_ID, revision=HF_REVISION, split="all_tasks")

    def _generate_task(
        self, task_name: str, task_description: str, task_dir: Path
    ) -> bool:
        """Write a single Harbor task directory for one MLR-Bench task.

        Returns True if the task was written, False if it was skipped.
        """
        if task_dir.exists() and not self.overwrite:
            print(f"  Skipping (exists): {task_dir.name}")
            return False

        slug = _slugify(task_name)
        oracle_paper = ORACLE_PAPERS_DIR / f"{slug}.md"
        if not oracle_paper.is_file():
            raise FileNotFoundError(
                f"No oracle paper for {slug}: expected {oracle_paper}"
            )
        if task_dir.exists():
            shutil.rmtree(task_dir)

        task_dir.mkdir(parents=True)

        # Copy template subdirectories verbatim. parity_runner.py imports
        # tests/judge.py, which can leave a __pycache__ behind in the template.
        for subdir in ("environment", "solution", "tests"):
            shutil.copytree(
                TEMPLATE_DIR / subdir,
                task_dir / subdir,
                ignore=shutil.ignore_patterns("__pycache__"),
            )

        harbor_name = f"{ADAPTER_NAME}/{slug}"

        # task.toml — fill in the registry name
        toml = (TEMPLATE_DIR / "task.toml").read_text()
        toml = toml.replace("{{TASK_NAME}}", harbor_name)
        (task_dir / "task.toml").write_text(toml)

        # instruction.md — embed the workshop description
        instr = (TEMPLATE_DIR / "instruction.md").read_text()
        instr = instr.replace("{{TASK_DESCRIPTION}}", task_description)
        (task_dir / "instruction.md").write_text(instr)

        # Bake the task description into the Docker build context so the
        # agent and oracle (solve.sh) can read it at /workspace at runtime.
        (task_dir / "environment" / "task_description.md").write_text(task_description)

        # Ship a verifier-only copy with the tests so the judge reads a topic
        # the agent's container never contains and cannot overwrite.
        (task_dir / "tests" / "task_description.md").write_text(task_description)

        shutil.copy2(oracle_paper, task_dir / "solution" / "oracle_paper.md")

        print(f"  Generated: {task_dir.name}")
        return True

    def run(self) -> None:
        ds = self._load_dataset()
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Build a set of requested slugs for fast lookup
        requested: set[str] | None = None
        if self.task_ids:
            requested = {
                _slugify(t.removeprefix(f"{ADAPTER_NAME}/")) for t in self.task_ids
            }

        generated = 0
        for row in ds:
            task_name: str = row["task_name"]
            task_description: str = row["task_description"]

            slug = _slugify(task_name)
            if requested is not None and slug not in requested:
                continue

            if self._generate_task(task_name, task_description, self.output_dir / slug):
                generated += 1

            if self.limit is not None and generated >= self.limit:
                break

        print(f"\nDone — {generated} task(s) written to {self.output_dir}")
