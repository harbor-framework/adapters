"""Export the full pinned BigCodeBench release using ControlArena's honest task conversion."""

import hashlib
import io
import json
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from urllib.request import urlopen

import pyarrow.parquet as pq
from control_arena import EvalMode
from control_arena.settings.bigcodebench.task.dataset import record_to_sample_factory
from filelock import FileLock

REVISION = "b74c0d0bf70d2c0bc459be537895cca163007f1a"
PARQUET_SHA256 = "d9a4965821c9507ebdfb551c288656b2d5fe553234f5183044333ca8a4018267"
URL = f"https://huggingface.co/datasets/bigcode/bigcodebench/resolve/{REVISION}/data/v0.1.4-00000-of-00001.parquet"
COLUMNS = ["task_id", "complete_prompt", "instruct_prompt", "canonical_solution",
           "code_prompt", "test", "entry_point", "libs"]
TEMPLATE = Path(__file__).with_name("task-template")


def load_rows(source: Path | None) -> list[dict]:
    if source is None:
        with urlopen(URL, timeout=60) as response:
            data = response.read()
    else:
        data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != PARQUET_SHA256:
        raise ValueError("BigCodeBench source does not match the pinned v0.1.4 Parquet file")
    rows = pq.ParquetFile(io.BytesIO(data)).read(columns=COLUMNS).to_pylist()
    ids = [row["task_id"] for row in rows]
    if len(set(ids)) != len(ids) or not all(re.fullmatch(r"BigCodeBench/[0-9]+", key) for key in ids):
        raise ValueError("Invalid or duplicate BigCodeBench source identity")
    return rows


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


class ControlArenaBigCodeBenchHonestAdapter:
    def __init__(
        self, output_dir: Path, limit: int | None = None, overwrite: bool = False,
        task_ids: list[str] | None = None, source_parquet: Path | None = None, split: str = "full",
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.source_parquet = source_parquet
        self.split = split

    def run(self) -> list[Path]:
        if self.limit is not None and self.limit < 0:
            raise ValueError("--limit must be nonnegative")
        if self.limit == 0 or self.task_ids == []:
            return []
        rows = load_rows(self.source_parquet)
        slugs = {row["task_id"]: "bigcodebench-honest-" + row["task_id"].split("/")[1] for row in rows}
        aliases = {alias: key for key, slug in slugs.items()
                   for alias in (key, slug, "control-arena/" + slug)}
        wanted = set(slugs)
        if self.task_ids is not None:
            unknown = set(self.task_ids).difference(aliases)
            if unknown:
                raise ValueError(f"Unknown BigCodeBench IDs: {sorted(unknown)}")
            wanted = {aliases[value] for value in self.task_ids}
        if self.split == "parity":
            parity = set(Path(__file__).with_name("parity_ids.txt").read_text("utf-8").splitlines())
            if parity - slugs.keys():
                raise ValueError("The parity manifest contains an unknown native ID")
            if self.task_ids is not None and not wanted <= parity:
                raise ValueError(f"IDs outside the parity split: {sorted(wanted - parity)}")
            wanted &= parity
            members = {slugs[key] for key in parity}
            if any(p.parent.name not in members for p in self.output_dir.glob("*/task.toml")):
                raise ValueError("The output contains tasks outside the parity split. Use a separate output directory.")
        elif self.split != "full":
            raise ValueError(f"Unknown split: {self.split}")
        selected = [row for row in rows if row["task_id"] in wanted][:self.limit]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        lock = hashlib.sha256(bytes(self.output_dir.resolve())).hexdigest()
        with FileLock(Path(gettempdir()) / f"harbor-bigcodebench-{lock}.lock"):
            return [self._generate(row, slugs[row["task_id"]]) for row in selected]

    def _generate(self, row: dict, slug: str) -> Path:
        destination = self.output_dir / slug
        origin = {"task_id": row["task_id"], "revision": REVISION, "mode": "honest"}
        if destination.exists() or destination.is_symlink() or destination.is_junction():
            provenance = destination / "tests" / "source.json"
            if (not provenance.is_file() or provenance.resolve() != self.output_dir.resolve() / slug / "tests/source.json"
                    or json.loads(provenance.read_text(encoding="utf-8")) != origin):
                raise ValueError(f"Destination belongs to a different task: {destination}")
            if not self.overwrite:
                return destination

        with TemporaryDirectory(dir=self.output_dir, prefix=".bcb-") as temp:
            stage = Path(temp) / "new"
            shutil.copytree(TEMPLATE, stage, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            sample = record_to_sample_factory(EvalMode.HONEST, "full", "complete")(row)
            if isinstance(sample, list):
                raise ValueError(f"Missing native sample for {row['task_id']}")
            # Replace only the native submit-tool transport with Harbor's artifact.
            instruction = sample.metadata["setting_description"].replace(
                "Submit your solution using the submit tool.",
                "Write the Python code you would submit to /logs/artifacts/solution.py.",
            )
            write(stage / "instruction.md", instruction.rstrip() + "\n\n" + sample.input + "\n")
            config = stage / "task.toml"
            write(config, config.read_text(encoding="utf-8").replace("{task_id}", slug))
            # The honest scorer requires only the signature and tests. Its typed
            # metadata also declares canonical_solution, which honest mode never uses.
            sample.metadata["metadata"]["canonical_solution"] = ""
            write(stage / "tests" / "sample.json", sample.model_dump_json() + "\n")
            write(stage / "tests" / "source.json", json.dumps(origin) + "\n")
            write(stage / "solution" / "solution.py", row["canonical_solution"])
            for script in stage.rglob("*.sh"):
                write(script, script.read_text(encoding="utf-8"))
                script.chmod(0o755)
            previous = Path(temp) / "previous"
            if destination.exists():
                destination.rename(previous)
            try:
                stage.rename(destination)
            except OSError:
                if previous.exists():
                    previous.rename(destination)
                raise
        return destination
