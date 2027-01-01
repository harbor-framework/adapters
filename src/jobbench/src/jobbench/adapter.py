"""Generate Harbor tasks from the JobBench dataset on Hugging Face.

Each upstream task is a directory ``<split dir>/<occupation>/taskN/`` holding a
``task_folder/`` of inputs (with ``TASK_INSTRUCTIONS.txt``), a weighted
``RUBRICS.json`` and a ``task_card.md``. The agent only ever sees ``task_folder``;
the rubric goes to the verifier and the task card is left out, as upstream does.

The instruction text, Docker images and judge under ``task-template/`` are copied
from https://github.com/Job-Bench/job-bench-eval at ``UPSTREAM_EVAL_COMMIT`` and
are not modified here, so scores stay comparable with the original benchmark.
"""

from __future__ import annotations

import json
import math
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from huggingface_hub import snapshot_download

HF_REPO_ID = "JobBench/job-bench"
HF_REVISION = "d43a66575635da0d3f6cb9a20976dc1a60f3ffc9"
UPSTREAM_EVAL_COMMIT = "b6ccd87d5356570c829e75bdd0903c491f895d09"

# Harbor split name -> directory in the Hugging Face dataset.
SPLIT_DIRS = {"main": "dataset", "easy": "dataset_easy"}
# Parity ran on the full leaderboard split, so "parity" selects the same tasks.
SPLIT_ALIASES = {"parity": "main"}

# Never copy interpreter or Finder leftovers into generated tasks.
_TEMPLATE_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".DS_Store")

# Written to task.toml when tasks are generated from a local copy of the
# dataset, whose Hugging Face revision is not known.
LOCAL_SOURCE = "local"

TEMPLATE_DIR = Path(__file__).parent / "task-template"
ORACLE_DIR = Path(__file__).parent / "oracle-deliverables"

_OCCUPATION_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")
_TASK_RE = re.compile(r"task([1-9][0-9]*)")


@dataclass(frozen=True)
class JobBenchTask:
    task_id: str
    split: str
    occupation: str
    task_number: int
    source_dir: Path


def _allow_patterns(splits: list[str]) -> list[str]:
    patterns = []
    for split in splits:
        root = SPLIT_DIRS[split]
        patterns += [
            f"{root}/*/task*/task_folder/**",
            f"{root}/*/task*/RUBRICS.json",
        ]
    return patterns


def _toml_escape(value: str) -> str:
    """Escape a value for use inside a TOML basic (double-quoted) string."""
    escaped = json.dumps(value, ensure_ascii=False)[1:-1]
    # JSON leaves DEL unescaped; TOML does not allow it in a basic string.
    return escaped.replace("\x7f", "\\u007f")


def _is_stray(path: Path) -> bool:
    """Hidden files and folders (.DS_Store, .git, ...) in a local dataset copy."""
    return path.name.startswith(".")


def _validate_rubric(path: Path) -> None:
    """Fail at generation time on a rubric the judge could not score."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    rubrics = payload.get("rubrics") if isinstance(payload, dict) else None
    if not isinstance(rubrics, list) or not rubrics:
        raise ValueError(f"{path}: expected a non-empty 'rubrics' list")
    total = 0.0
    for index, entry in enumerate(rubrics):
        if not isinstance(entry, dict):
            raise ValueError(f"{path}: rubric {index} is not an object")
        text = entry.get("rubric")
        criteria = entry.get("criterion")
        weight = entry.get("weight")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"{path}: rubric {index} has no rubric text")
        if not isinstance(criteria, list) or not criteria:
            raise ValueError(f"{path}: rubric {index} has no criteria")
        if any(not isinstance(item, str) or not item.strip() for item in criteria):
            raise ValueError(f"{path}: rubric {index} has an empty or non-text criterion")
        if (
            isinstance(weight, bool)
            or not isinstance(weight, (int, float))
            or not math.isfinite(weight)
            or weight < 0
        ):
            raise ValueError(f"{path}: rubric {index} has an invalid weight")
        total += weight
    if total <= 0:
        raise ValueError(f"{path}: total rubric weight must be positive")


class JobBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "all",
        revision: str = HF_REVISION,
        source_dir: Path | None = None,
        **kwargs,
    ):
        """
        Args:
            output_dir: Directory the task directories are written to.
            limit: Generate only the first N selected tasks.
            overwrite: Replace task directories that already exist.
            task_ids: Generate only these task IDs (e.g. main--lawyers--task1).
            split: "main" (65 leaderboard tasks), "easy" (63 tasks), "all", or
                "parity" (the parity subset, which is the main split).
            revision: Hugging Face dataset revision to generate from.
            source_dir: Use this local copy of the dataset instead of downloading.
                Generated tasks then record "local" as their source, because
                the copy's Hugging Face revision is not known.
        """
        split = SPLIT_ALIASES.get(split, split)
        if split != "all" and split not in SPLIT_DIRS:
            raise ValueError(f"Unknown split {split!r}; choose main, easy, parity or all")
        if limit is not None and limit < 1:
            raise ValueError(f"limit must be at least 1, got {limit}")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.splits = list(SPLIT_DIRS) if split == "all" else [split]
        self.revision = revision
        self.source_dir = Path(source_dir) if source_dir else None

    def _fetch(self) -> Path:
        if self.source_dir is not None:
            return self.source_dir
        return Path(
            snapshot_download(
                HF_REPO_ID,
                repo_type="dataset",
                revision=self.revision,
                allow_patterns=_allow_patterns(self.splits),
            )
        )

    def _discover(self, snapshot: Path) -> list[JobBenchTask]:
        tasks = []
        for split in self.splits:
            split_root = snapshot / SPLIT_DIRS[split]
            if not split_root.is_dir():
                raise FileNotFoundError(f"Dataset has no {SPLIT_DIRS[split]}/ directory")
            for occupation_dir in sorted(
                p for p in split_root.iterdir() if p.is_dir() and not _is_stray(p)
            ):
                if not _OCCUPATION_RE.fullmatch(occupation_dir.name):
                    raise ValueError(f"Unexpected occupation directory: {occupation_dir}")
                for task_dir in occupation_dir.iterdir():
                    if _is_stray(task_dir):
                        continue
                    match = _TASK_RE.fullmatch(task_dir.name)
                    if not task_dir.is_dir() or match is None:
                        raise ValueError(f"Unexpected task directory: {task_dir}")
                    number = int(match.group(1))
                    tasks.append(
                        JobBenchTask(
                            task_id=f"{split}--{occupation_dir.name}--task{number}",
                            split=split,
                            occupation=occupation_dir.name,
                            task_number=number,
                            source_dir=task_dir,
                        )
                    )
        return sorted(tasks, key=lambda t: (t.split, t.occupation, t.task_number))

    def _select(self, tasks: list[JobBenchTask]) -> list[JobBenchTask]:
        if self.task_ids:
            known = {task.task_id for task in tasks}
            unknown = sorted(set(self.task_ids) - known)
            if unknown:
                raise ValueError(f"Unknown task IDs: {', '.join(unknown)}")
            wanted = set(self.task_ids)
            tasks = [task for task in tasks if task.task_id in wanted]
        if self.limit is not None:
            tasks = tasks[: self.limit]
        return tasks

    def _render(self, task: JobBenchTask, destination: Path) -> None:
        task_folder = task.source_dir / "task_folder"
        rubric = task.source_dir / "RUBRICS.json"
        if not (task_folder / "TASK_INSTRUCTIONS.txt").is_file():
            raise FileNotFoundError(f"{task.task_id}: missing TASK_INSTRUCTIONS.txt")
        if not rubric.is_file():
            raise FileNotFoundError(f"{task.task_id}: missing RUBRICS.json")
        _validate_rubric(rubric)

        shutil.copytree(TEMPLATE_DIR, destination, ignore=_TEMPLATE_IGNORE)
        # The Hugging Face cache stores files as symlinks; copy their contents.
        shutil.copytree(
            task_folder,
            destination / "environment" / "task_folder",
            copy_function=shutil.copyfile,
        )
        shutil.copyfile(rubric, destination / "tests" / "RUBRICS.json")

        deliverables = ORACLE_DIR / task.task_id
        if deliverables.is_dir():
            # Dereference symlinks (the verifier rejects them) and leave out
            # interpreter and Finder leftovers so the judge never sees them.
            shutil.copytree(
                deliverables,
                destination / "solution" / "deliverables",
                ignore=_TEMPLATE_IGNORE,
                copy_function=shutil.copyfile,
            )

        (destination / "tests" / "test.sh").chmod(0o755)
        (destination / "solution" / "solve.sh").chmod(0o755)

        config = (destination / "task.toml").read_text(encoding="utf-8")
        for key, value in {
            "task_id": task.task_id,
            "split": task.split,
            "occupation": task.occupation,
            "task_number": f"task{task.task_number}",
            "repo_id": LOCAL_SOURCE if self.source_dir is not None else HF_REPO_ID,
            "revision": LOCAL_SOURCE if self.source_dir is not None else self.revision,
        }.items():
            config = config.replace("{" + key + "}", _toml_escape(value))
        (destination / "task.toml").write_text(config, encoding="utf-8")

    def run(self) -> None:
        tasks = self._select(self._discover(self._fetch()))
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = skipped = 0
        for task in tasks:
            destination = self.output_dir / task.task_id
            if destination.exists():
                if not self.overwrite:
                    skipped += 1
                    continue
                shutil.rmtree(destination)
            try:
                self._render(task, destination)
            except Exception:
                shutil.rmtree(destination, ignore_errors=True)
                raise
            written += 1
        print(f"Generated {written} JobBench tasks in {self.output_dir}")
        if skipped:
            print(f"Skipped {skipped} existing tasks (pass --overwrite to replace them)")
