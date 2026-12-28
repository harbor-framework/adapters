"""Convert OpenAI's encrypted BrowseComp test set into Harbor tasks."""

from __future__ import annotations

import hashlib
import io
import json
import random
import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import pandas

from .official import (
    GRADER_PATTERN,
    GRADER_TEMPLATE,
    OFFICIAL_CANDIDATE_MAX_TOKENS,
    OFFICIAL_CANDIDATE_MODEL,
    OFFICIAL_CANDIDATE_TEMPERATURE,
    OFFICIAL_DATASET_SHA256,
    OFFICIAL_DATASET_URL,
    OFFICIAL_GRADER_MAX_TOKENS,
    OFFICIAL_GRADER_MODEL,
    OFFICIAL_GRADER_TEMPERATURE,
    OFFICIAL_SAMPLE_SEED,
    OFFICIAL_SOURCE_REVISION,
    OFFICIAL_SOURCE_URL,
    OFFICIAL_SYSTEM_MESSAGE,
    OFFICIAL_TASK_COUNT,
    decrypt,
)

TEMPLATE_DIR = Path(__file__).parent / "task-template"
REQUIRED_COLUMNS = frozenset({"problem", "answer", "problem_topic", "canary"})


def _write_posix_text(path: Path, text: str) -> None:
    """Write LF-only text: generated tasks execute in POSIX containers, and
    rendered bytes must not vary with the host OS."""
    path.write_text(text, encoding="utf-8", newline="\n")


@dataclass(frozen=True, slots=True)
class BrowseCompTask:
    """One decrypted BrowseComp record."""

    index: int
    problem: str
    answer: str

    @property
    def task_id(self) -> str:
        """Return the stable Harbor task identifier derived from CSV row order."""
        return f"browsecomp-{self.index:04d}"


class BrowseCompAdapter:
    """Generate Harbor tasks while preserving OpenAI's reference protocol."""

    NAME = "browsecomp"

    def __init__(
        self,
        output_dir: Path,
        *,
        dataset_source: str | Path | None = None,
        limit: int | None = None,
        examples: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        verify_dataset: bool = True,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.dataset_source = dataset_source
        self.limit = limit
        # Upstream's ``if args.examples`` check treats 0 as the full dataset.
        self.examples = None if examples == 0 else examples
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.verify_dataset = verify_dataset

        if limit is not None and limit < 0:
            raise ValueError("limit must be non-negative")
        if examples is not None and examples < 0:
            raise ValueError("examples must be non-negative")
        if self.examples is not None and (limit is not None or task_ids is not None):
            raise ValueError("examples cannot be combined with limit or task_ids")

    @staticmethod
    def _parse_task_id(raw_task_id: str) -> int:
        value = raw_task_id.strip()
        package_prefix = "openai/browsecomp__"
        if value.startswith(package_prefix):
            value = value.removeprefix(package_prefix)
        for prefix in ("browsecomp-", "browsecomp_"):
            if value.startswith(prefix):
                value = value.removeprefix(prefix)
                break
        try:
            index = int(value)
        except ValueError as exc:
            raise ValueError(f"Invalid BrowseComp task ID: {raw_task_id!r}") from exc
        if index < 1:
            raise ValueError(f"Invalid BrowseComp task ID: {raw_task_id!r}")
        return index

    @classmethod
    def _parse_task_ids(cls, raw_task_ids: list[str] | None) -> set[int] | None:
        if raw_task_ids is None:
            return None
        parsed: set[int] = set()
        for item in raw_task_ids:
            for token in item.split(","):
                if token.strip():
                    parsed.add(cls._parse_task_id(token))
        return parsed

    def _read_dataset_bytes(self) -> bytes:
        source = self.dataset_source or OFFICIAL_DATASET_URL
        if isinstance(source, Path):
            if not source.is_file():
                raise FileNotFoundError(f"BrowseComp dataset not found: {source}")
            return source.read_bytes()

        if source.startswith(("http://", "https://")):
            with urlopen(source, timeout=60) as response:  # noqa: S310
                return response.read()

        path = Path(source)
        if not path.is_file():
            raise FileNotFoundError(f"BrowseComp dataset not found: {path}")
        return path.read_bytes()

    def load_rows(self) -> list[dict[str, str]]:
        dataset_bytes = self._read_dataset_bytes()
        if self.verify_dataset:
            digest = hashlib.sha256(dataset_bytes).hexdigest()
            if digest != OFFICIAL_DATASET_SHA256:
                raise ValueError(
                    "BrowseComp dataset checksum mismatch: expected the pinned "
                    f"official SHA-256 {OFFICIAL_DATASET_SHA256}, got {digest}"
                )

        try:
            frame = pandas.read_csv(io.BytesIO(dataset_bytes))
        except Exception as exc:
            raise ValueError("Failed to parse the BrowseComp CSV") from exc

        missing_columns = REQUIRED_COLUMNS.difference(frame.columns)
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise ValueError(
                f"BrowseComp dataset is missing required columns: {missing}"
            )
        if self.verify_dataset and len(frame) != OFFICIAL_TASK_COUNT:
            raise ValueError(
                "BrowseComp dataset row-count mismatch: expected "
                f"{OFFICIAL_TASK_COUNT}, got {len(frame)}"
            )

        return frame.to_dict(orient="records")

    @classmethod
    def decrypt_row(cls, rows: list[dict[str, str]], index: int) -> BrowseCompTask:
        if not 1 <= index <= len(rows):
            raise ValueError(f"Unknown BrowseComp row: {index}")
        row = rows[index - 1]
        canary = cls._require_text(row["canary"], "canary", index)
        return BrowseCompTask(
            index=index,
            problem=decrypt(
                cls._require_text(row["problem"], "problem", index), canary
            ),
            answer=decrypt(cls._require_text(row["answer"], "answer", index), canary),
        )

    @staticmethod
    def _require_text(value: object, field: str, index: int) -> str:
        if not isinstance(value, str) or not value:
            raise ValueError(f"BrowseComp row {index} has an invalid {field!r} value")
        return value

    def select_indices(self, count: int) -> list[int]:
        tasks = range(1, count + 1)
        if self.examples is not None:
            if self.examples > count:
                raise ValueError(f"examples must not exceed the dataset size ({count})")
            return random.Random(OFFICIAL_SAMPLE_SEED).sample(tasks, self.examples)

        requested_indexes = self._parse_task_ids(self.task_ids)
        selected = list(tasks)
        if requested_indexes is not None:
            available_indexes = set(tasks)
            missing_indexes = requested_indexes.difference(available_indexes)
            if missing_indexes:
                missing = ", ".join(str(index) for index in sorted(missing_indexes))
                raise ValueError(f"Unknown BrowseComp task IDs: {missing}")
            selected = [index for index in tasks if index in requested_indexes]
        if self.limit is not None:
            selected = selected[: self.limit]
        return selected

    @staticmethod
    def _protocol_payload() -> dict[str, object]:
        return {
            "source_revision": OFFICIAL_SOURCE_REVISION,
            "source_url": OFFICIAL_SOURCE_URL,
            "upstream_candidate_model": OFFICIAL_CANDIDATE_MODEL,
            "upstream_candidate_temperature": OFFICIAL_CANDIDATE_TEMPERATURE,
            "upstream_candidate_max_tokens": OFFICIAL_CANDIDATE_MAX_TOKENS,
            "grader_template": GRADER_TEMPLATE,
            "grader_pattern": GRADER_PATTERN,
            "grader_model": OFFICIAL_GRADER_MODEL,
            "system_message": OFFICIAL_SYSTEM_MESSAGE,
            "temperature": OFFICIAL_GRADER_TEMPERATURE,
            "max_tokens": OFFICIAL_GRADER_MAX_TOKENS,
        }

    @classmethod
    def scaffold_files(cls, index: int) -> dict[Path, str]:
        public_paths = (
            "task.toml",
            "instruction.md",
            "environment/Dockerfile",
            "solution/solve.sh",
            "tests/test.sh",
            "tests/Dockerfile",
            "tests/grader.py",
        )
        files = {
            Path(name): (TEMPLATE_DIR / name).read_text(encoding="utf-8")
            for name in public_paths
        }
        config = Path("task.toml")
        files[config] = (
            files[config]
            .replace("{task_id}", f"browsecomp-{index:04d}")
            .replace("{row}", str(index))
            .replace("{dataset_sha256}", OFFICIAL_DATASET_SHA256)
        )
        files[Path("tests/official_protocol.json")] = (
            json.dumps(cls._protocol_payload(), indent=2, ensure_ascii=False) + "\n"
        )
        return files

    def _render_scaffold(self, index: int, task_dir: Path) -> None:
        for path, content in self.scaffold_files(index).items():
            destination = task_dir / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            _write_posix_text(destination, content)
        for path in ("tests/test.sh", "solution/solve.sh"):
            (task_dir / path).chmod(0o755)

    def run(self) -> list[Path]:
        """Export content-free registry scaffolds, including when used offline."""
        count = (
            len(self.load_rows())
            if self.dataset_source is not None
            else OFFICIAL_TASK_COUNT
        )
        indices = self.select_indices(count)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        replaced = (
            {f"browsecomp-{index:04d}" for index in indices}
            if self.overwrite
            else set()
        )
        # A legacy export holds plaintext answers. Never leave one beside
        # publishable scaffolds, even when this run selects only a subset.
        for item in self.output_dir.iterdir():
            if item.is_dir() and item.name not in replaced:
                read_scaffold_index(item)
        result = []
        for index in indices:
            task_dir = self.output_dir / f"browsecomp-{index:04d}"
            if self.overwrite or not task_dir.exists():
                with TemporaryDirectory(dir=self.output_dir.parent) as staging:
                    ready = Path(staging) / "task"
                    self._render_scaffold(index, ready)
                    if task_dir.exists():
                        shutil.rmtree(task_dir)
                    ready.replace(task_dir)
            result.append(task_dir)
        return result


def read_scaffold_index(task_dir: Path) -> int:
    """Validate the public manifest before using its 1-based row selector."""
    config = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
    metadata = config["metadata"]
    index = metadata.get("browsecomp_row")
    if (
        type(index) is not int
        or not 1 <= index <= OFFICIAL_TASK_COUNT
        or metadata.get("dataset_sha256") != OFFICIAL_DATASET_SHA256
        or config["task"]["name"] != f"openai/browsecomp__browsecomp-{index:04d}"
        or config.get("environment", {}).get("env", {}).get("BROWSECOMP_RUNTIME")
        != "${BROWSECOMP_USE_LAUNCHER}"
    ):
        raise ValueError(
            f"Expected a BrowseComp registry scaffold in {task_dir}; use a fresh directory for export."
        )
    return index
