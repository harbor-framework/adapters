"""Export content-free BrowseComp scaffolds; resolve questions only on the runner."""

from __future__ import annotations

import json
import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .official import OFFICIAL_DATASET_SHA256, OFFICIAL_TASK_COUNT

TEMPLATE_DIR = Path(__file__).resolve().parent / "task-template"
SCAFFOLD_NOTICE = (
    "This task is a registry scaffold. Use `browsecomp run -c <job.yaml>` "
    "to load the current question privately before starting Harbor.\n"
)


@dataclass(frozen=True, repr=False)
class BrowseCompTask:
    """Private runtime record preserving the contribution's one-based IDs."""

    index: int
    problem: str
    answer: str


def task_directory_name(index: int) -> str:
    if type(index) is not int or not 1 <= index <= OFFICIAL_TASK_COUNT:
        raise ValueError("BrowseComp task index is outside the official dataset")
    return f"browsecomp_{index:03d}"


def read_scaffold_index(scaffold: Path) -> int:
    """Validate the public row/checksum selector without loading dataset content."""
    if scaffold.is_symlink() or any(path.is_symlink() for path in scaffold.rglob("*")):
        raise ValueError("Scaffolds must contain regular files, not symlinks")
    manifest = json.loads((scaffold / "scaffold.json").read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1:
        raise ValueError("Unsupported BrowseComp scaffold schema")
    index = manifest.get("row")
    name = task_directory_name(index)
    if manifest.get("dataset_sha256") != OFFICIAL_DATASET_SHA256:
        raise ValueError("Scaffold dataset checksum differs from the official pin")
    if manifest.get("task_name") != f"browsecomp/{name}":
        raise ValueError("Scaffold row and stable task name disagree")
    config = tomllib.loads((scaffold / "task.toml").read_text(encoding="utf-8"))
    metadata = config.get("metadata", {})
    if (
        config.get("task", {}).get("name") != manifest["task_name"]
        or metadata.get("browsecomp_row") != index
        or metadata.get("dataset_sha256") != OFFICIAL_DATASET_SHA256
        or config.get("environment", {}).get("env", {}).get("BROWSECOMP_RUNTIME")
        != "${BROWSECOMP_USE_LAUNCHER}"
        or config.get("verifier", {}).get("environment_mode") != "separate"
        or "/app/answer.txt" not in config.get("artifacts", [])
    ):
        raise ValueError(
            "Scaffold manifest, task definition and isolation contract disagree"
        )
    if (scaffold / "instruction.md").read_text(encoding="utf-8") != SCAFFOLD_NOTICE:
        raise ValueError("Expected a public scaffold, not a resolved or legacy task")
    return index


class BrowseCompAdapter:
    NAME = "BrowseComp"

    def __init__(
        self,
        task_dir: Path,
        csv_path: Path | None = None,
        *,
        limit: int | None = None,
        task_ids: set[int] | None = None,
        overwrite: bool = False,
    ) -> None:
        if csv_path is not None:
            raise ValueError(
                "Scaffold export is offline; pass --csv-path to browsecomp run"
            )
        if limit is not None and limit < 0:
            raise ValueError("limit must be nonnegative")
        self.output_dir = Path(task_dir)
        self.task_dir = self.output_dir
        self.overwrite = overwrite
        selected = list(range(1, OFFICIAL_TASK_COUNT + 1))
        if task_ids is not None:
            for index in task_ids:
                task_directory_name(index)
            selected = [index for index in selected if index in task_ids]
        self.indices = selected if limit is None else selected[:limit]

    def generate_task(self, index: int) -> None:
        name = task_directory_name(index)
        output = self.output_dir / name
        if output.exists() or output.is_symlink():
            read_scaffold_index(output)
            if not self.overwrite:
                return
            shutil.rmtree(output)
        shutil.copytree(TEMPLATE_DIR, output)
        (output / "instruction.md").write_text(SCAFFOLD_NOTICE, encoding="utf-8")
        config = (output / "task.toml").read_text(encoding="utf-8")
        config = config.replace("__TASK_NAME__", name)
        config = config.replace("__ROW__", str(index))
        config = config.replace("__DATASET_SHA256__", OFFICIAL_DATASET_SHA256)
        (output / "task.toml").write_text(config, encoding="utf-8")
        manifest = {
            "schema_version": 1,
            "task_name": f"browsecomp/{name}",
            "row": index,
            "dataset_sha256": OFFICIAL_DATASET_SHA256,
        }
        (output / "scaffold.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )

    def generate_all_tasks(self) -> None:
        for index in self.indices:
            self.generate_task(index)

    def run(self) -> None:
        if self.output_dir.is_symlink():
            raise ValueError("Scaffold output must not be a symlink")
        if self.output_dir.exists():
            for existing in self.output_dir.iterdir():
                if not existing.is_dir():
                    raise ValueError(
                        "Use a fresh output directory containing only public scaffolds"
                    )
                read_scaffold_index(existing)
        self.generate_all_tasks()
