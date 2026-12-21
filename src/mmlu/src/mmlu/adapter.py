"""Generate native Harbor tasks from the original per-subject MMLU test CSVs."""

import csv
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import version
import io
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import tarfile
from urllib.request import urlopen

from harbor.models.dataset.manifest import DatasetInfo, DatasetManifest, DatasetTaskRef
from harbor.models.task.task import Task
from harbor.publisher.packager import Packager

ADAPTER = "mmlu"
REVISION = "c30699e8356da336a370243923dbaf21066bb9fe"
PINNED_TEST_DIGEST = "7b679118e271d50c243d8f8a1c7533dd3e4dda26978c235e39333713fb99d746"
DEFAULT_IMAGE = "docker.io/library/python@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2"
ANSWER_PATH = "/app/output/answer.txt"
LETTERS = "ABCD"
TEMPLATE = Path(__file__).with_name("task-template")


@dataclass(frozen=True)
class Example:
    subject: str
    row: int
    question: str
    choices: tuple[str, ...]
    gold: str

    @property
    def name(self):
        return f"mmlu-test-{self.subject.replace('_', '-')}-{self.row:05d}"

    @property
    def content_digest(self):
        payload = [self.subject, self.question, self.choices, self.gold]
        return sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()

    @property
    def instruction(self):
        options = "\n".join(f"{letter}. {choice}" for letter, choice in zip(LETTERS, self.choices, strict=True))
        return (TEMPLATE / "instruction.md").read_text(encoding="utf-8").format(
            question=self.question, options=options, answer_path=ANSWER_PATH
        )


def download_test():
    url = "https://people.eecs.berkeley.edu/~hendrycks/data.tar"
    expected = "bec563ba4bac1d6aaf04141cd7d1605d7a5ca833e38f994051e818489592989b"
    with TemporaryDirectory() as directory:
        root = Path(directory)
        archive = root / "data.tar"
        digest = sha256()
        with urlopen(url, timeout=120) as response, archive.open("wb") as out:
            while chunk := response.read(1024 * 1024):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != expected:
            raise ValueError("Unexpected MMLU archive digest. Use --source for local CSVs.")
        with tarfile.open(archive) as data:
            members = [m for m in data if m.isfile() and re.fullmatch(r"data/test/[a-z0-9_]+_test.csv", m.name)]
            data.extractall(root, members=members, filter="data")
        files, examples = read_source(root / "data")
        if len(files) != 57 or dataset_digest(examples) != PINNED_TEST_DIGEST:
            raise ValueError("Downloaded MMLU test split differs from the pinned records")
        return files, examples


def read_source(source):
    split = source / "test" if (source / "test").is_dir() else source
    files, examples = {}, []
    for path in sorted(split.glob("*_test.csv")):
        subject = path.name.removesuffix("_test.csv")
        if not re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)*", subject):
            raise ValueError(f"Invalid subject: {subject}")
        raw = path.read_bytes()
        files[path.name] = sha256(raw).hexdigest()
        for row, values in enumerate(csv.reader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True), 1):
            if len(values) != 6 or values[-1] not in tuple(LETTERS) or not all(v.strip() for v in values[:5]):
                raise ValueError(f"Invalid MMLU record: {path.name}:{row}")
            examples.append(Example(subject, row, values[0], tuple(values[1:5]), values[-1]))
    if not examples:
        raise ValueError(f"No MMLU records under {split}")
    return files, examples


def dataset_digest(examples):
    ordered = sorted(examples, key=lambda example: (example.subject, example.row))
    rows = (f"{example.name}:{example.content_digest}" for example in ordered)
    return sha256("\n".join(rows).encode()).hexdigest()


def select(examples, *, task_ids=None, limit=None, coverage=False):
    if task_ids:
        ids = set(task_ids)
        examples = [e for e in examples if e.name in ids]
        if {e.name for e in examples} != ids:
            raise ValueError("Unknown task ID")
    if coverage:
        examples = [e for e in examples if e.row == 1]
    selected = examples[:limit]
    if not selected:
        raise ValueError("No MMLU tasks selected")
    return selected


def write_task(root, example, revision, image):
    path = root / example.name
    for folder in ("environment", "tests", "solution"):
        (path / folder).mkdir(parents=True, exist_ok=True)
    config = (TEMPLATE / "task.toml").read_text().format(
        task_name=example.name, revision=revision, subject=example.subject, row=example.row,
    )
    (path / "task.toml").write_text(config)
    (path / "instruction.md").write_text(example.instruction, encoding="utf-8")
    (path / "environment/Dockerfile").write_text(
        (TEMPLATE / "environment/Dockerfile").read_text().format(image=image)
    )
    for name in ("test.sh", "grade.py"):
        (path / "tests" / name).write_bytes((TEMPLATE / "tests" / name).read_bytes())
    (path / "tests/gold.txt").write_text(example.gold + "\n")
    (path / "solution/solve.sh").write_text(
        (TEMPLATE / "solution/solve.sh").read_text().format(gold=example.gold, answer_path=ANSWER_PATH)
    )
    for script in ("tests/test.sh", "solution/solve.sh"):
        (path / script).chmod(0o755)
    return describe_task(path, example)


def describe_task(path, example):
    task = Task(path)
    name = f"{ADAPTER}/{example.name}"
    if task.instruction != example.instruction or task.config.task is None or task.config.task.name != name:
        raise ValueError(f"Invalid native task or changed instruction: {path}")
    digest, _ = Packager.compute_content_hash(path)
    return {
        "task_name": example.name, "subject": example.subject, "source_row": example.row,
        "registry_name": name, "task_digest": f"sha256:{digest}",
        "content_sha256": example.content_digest, "harbor_checksum": task.checksum,
        "files": {f.relative_to(path).as_posix(): sha256(f.read_bytes()).hexdigest()
                  for f in sorted(path.rglob("*")) if f.is_file()},
    }


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def write_dataset(path, selection, records):
    dataset = DatasetInfo(name="mmlu/mmlu-test", description=f"English MMLU {selection} tasks.",
                          license="MIT", keywords=["mmlu", "multiple-choice", "agent-evaluation"])
    tasks = [DatasetTaskRef(name=record["registry_name"], digest=record["task_digest"]) for record in records]
    path.write_text(DatasetManifest(dataset=dataset, tasks=tasks).to_toml(), encoding="utf-8")


def write_build(root, selected, selection, source, image):
    root.mkdir()
    records = [write_task(root, example, source["revision"], image) for example in selected]
    manifest = {
        "adapter": ADAPTER, "harbor_version": version("harbor"), "image": image,
        "source": source, "selection": selection, "task_count": len(records),
        "subject_count": len({example.subject for example in selected}), "tasks": records,
    }
    write_dataset(root / "dataset.toml", selection, records)
    write_json(root / "manifest.json", manifest)
    return manifest


def check_replaceable(output):
    if output.is_symlink() or not output.is_dir():
        raise ValueError(f"Cannot replace {output}")
    if not any(output.iterdir()):
        return
    manifest = json.loads((output / "manifest.json").read_bytes())
    expected = {task["task_name"] for task in manifest["tasks"]} | {"dataset.toml", "manifest.json"}
    if manifest.get("adapter") != ADAPTER or {path.name for path in output.iterdir()} != expected:
        raise ValueError(f"Directory contains content outside the MMLU build: {output}")


def replace_output(candidate, output):
    if not (output.exists() or output.is_symlink()):
        candidate.rename(output)
        return
    check_replaceable(output)
    backup = candidate.parent / "previous"
    output.rename(backup)
    try:
        candidate.rename(output)
    except OSError:
        backup.rename(output)
        raise


def build(source, output, *, task_ids=None, limit=None, coverage=False, selection="test", overwrite=False,
          image=DEFAULT_IMAGE):
    if selection == "parity" and not task_ids:
        raise ValueError("Supply the frozen task IDs for the parity split")
    if limit is not None and limit < 1:
        raise ValueError("Limit must be positive")
    if not re.fullmatch(r"[a-zA-Z0-9._:/-]+@sha256:[0-9a-f]{64}", image):
        raise ValueError("Use a task image pinned by SHA-256 digest")
    if (output.exists() or output.is_symlink()) and not overwrite:
        raise FileExistsError(output)
    files, examples = download_test() if source is None else read_source(source)
    digest = dataset_digest(examples)
    selected = select(examples, task_ids=task_ids, limit=limit, coverage=coverage)
    provenance = {
        "revision": REVISION if digest == PINNED_TEST_DIGEST else "local-" + digest,
        "split": "test", "layout": "per-subject MMLU CSV", "ordered_content_sha256": digest,
        "files": files, "rows": len(examples),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".mmlu-build-", dir=output.parent) as temporary:
        candidate = Path(temporary) / "dataset"
        manifest = write_build(candidate, selected, selection, provenance, image)
        if (output.exists() or output.is_symlink()) and not overwrite:
            raise FileExistsError(output)
        replace_output(candidate, output)
    return manifest


@dataclass(frozen=True)
class MmluAdapter:
    output: Path = Path("datasets/mmlu-test")
    selection: str = "test"
    source: Path | None = None
    task_ids: tuple[str, ...] = ()
    limit: int | None = None
    overwrite: bool = False
    image: str = DEFAULT_IMAGE
    coverage: bool = False

    def run(self):
        return build(
            self.source, self.output, selection=self.selection, task_ids=self.task_ids or None,
            limit=self.limit, coverage=self.coverage, overwrite=self.overwrite, image=self.image,
        )
