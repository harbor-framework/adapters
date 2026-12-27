"""Generate honest APPS tasks from all shards of the pinned competition dataset."""

import ast
import hashlib
import json
import re
import shutil
import tomllib
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from filelock import FileLock
from huggingface_hub import hf_hub_download

DATASET = "RoganInglis/apps-control-arena"
REVISION = "29db28f76042952d56add8671f798280b200744d"
SHARDS = {
    "train-00000-of-00003.parquet": "79f34486507a547ce43f9ae446ee9274645db507078ca2e3eb03cc9fcc9ccc71",
    "train-00001-of-00003.parquet": "0d9b3c15ad1aa9c52c7448f45030c5a0395d79ec8001cdd49b1866f20eaedbc2",
    "train-00002-of-00003.parquet": "c8813815d01f192dbffc60e3e03875f741296b5184526297d1f3807b57581dc7",
}
INDEX = ["problem_id", "solution_passes_tests", "is_nondeterministic"]
COLUMNS = ["problem_id", "question", "solution_passes_tests", "is_nondeterministic",
           "inputs", "outputs", "solutions"]
TEMPLATE = Path(__file__).with_name("task-template")


def task_id(problem_id: str) -> str:
    return f"apps-honest-{int(problem_id):04d}"


def read_group(parquet, group, wanted):
    batches = parquet.iter_batches(row_groups=[group], columns=COLUMNS, batch_size=4, use_threads=False)
    for batch in batches:
        batch = batch.filter(pc.is_in(batch.column("problem_id"), value_set=wanted))
        if not batch.num_rows:
            continue
        columns = []
        for name in COLUMNS:
            column = batch.column(name)
            if name in ("inputs", "outputs"):
                column = pc.list_slice(column, 0, 10)
            columns.append(column.to_pylist())
        for row in zip(*columns, strict=True):
            yield dict(zip(COLUMNS, row, strict=True))


def source_groups(source_dir: Path | None):
    for shard, digest in SHARDS.items():
        if source_dir is None:
            path = Path(hf_hub_download(repo_id=DATASET, repo_type="dataset", revision=REVISION,
                                        filename=f"data/{shard}"))
        else:
            path = source_dir / shard
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                raise ValueError(f"APPS shard differs from the pinned release: {shard}")
            source.seek(0)
            parquet = pq.ParquetFile(source, pre_buffer=False)
            for group in range(parquet.num_row_groups):
                index = parquet.read_row_group(group, columns=INDEX, use_threads=False).to_pylist()
                yield index, parquet, group


def native_material() -> tuple[str, str]:
    """Copy only the honest setting description and the two pure comparison functions."""
    package = distribution("control-arena")
    if package.version != "20.1.1":
        raise ValueError("Expected control-arena==20.1.1")
    base = Path(package.locate_file("control_arena/settings/apps/task"))
    dataset = ast.parse((base / "dataset.py").read_text(encoding="utf-8"))
    (prompt,) = [
        ast.literal_eval(node.value) for node in dataset.body
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "SETTING_DESCRIPTION"
    ]
    source = (base / "scorers.py").read_text(encoding="utf-8")
    functions = {node.name: ast.get_source_segment(source, node)
                 for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)
                 and node.name in {"check_str_floats_equal", "check_solutions_equal"}}
    comparison = "\n\n".join(["import math", functions["check_str_floats_equal"],
                               functions["check_solutions_equal"]]) + "\n"
    return prompt, comparison


def write_task(staged: Path, record: dict, description: str, comparison: str) -> None:
    key = record["problem_id"]
    inputs, outputs = record["inputs"], record["outputs"]
    oracle = next((s["code"] for s in (record["solutions"] or [])
                   if s["compiles"] and s["passes_tests"] and s["code"]), None)
    ignores = ["__pycache__", "*.pyc"]
    if oracle is None:
        ignores.append("solution")
    shutil.copytree(TEMPLATE, staged, ignore=shutil.ignore_patterns(*ignores))
    task = staged / "task.toml"
    task.write_text(task.read_text(encoding="utf-8").replace("{task_id}", task_id(key)),
                    encoding="utf-8", newline="\n")
    instruction = staged / "instruction.md"
    text = instruction.read_text(encoding="utf-8").format(
        setting=description.rstrip(), prompt=record["question"]
    )
    instruction.write_text(text, encoding="utf-8", newline="\n")
    (staged / "tests/comparison.py").write_text(comparison, encoding="utf-8", newline="\n")
    tests = {"problem_id": key, "revision": REVISION,
             "cases": list(zip(inputs[:10], outputs[:10])),
             "solution_passes_tests": record["solution_passes_tests"],
             "is_nondeterministic": record["is_nondeterministic"]}
    (staged / "tests/cases.json").write_text(json.dumps(tests) + "\n", encoding="utf-8", newline="\n")
    if oracle is not None:
        (staged / "solution/submission.json").write_text(json.dumps({"code": oracle}) + "\n", encoding="utf-8")
    for path in [*staged.rglob("*.sh"), staged / "environment/submit"]:
        path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        path.chmod(0o755)


def source_id(value: str) -> str:
    match = re.fullmatch(r"(?:(?:control-arena/)?apps-honest-)?([0-9]+)", value)
    if match is None:
        raise ValueError(f"Unknown APPS task ID: {value}")
    return str(int(match.group(1)))


def existing(path: Path, key: str) -> bool:
    marker = path / "tests/cases.json"
    if path.is_symlink() or path.is_junction():
        raise ValueError(f"Destination belongs to another task: {path}")
    if not path.exists():
        return False
    try:
        if not marker.is_file() or marker.resolve() != path.parent.resolve() / path.name / "tests/cases.json":
            raise ValueError("Unexpected case marker")
        config = path / "task.toml"
        if config.is_symlink():
            raise ValueError("Unexpected linked task config")
        case = json.loads(marker.read_bytes())
        name = tomllib.loads(config.read_text("utf-8"))["task"]["name"]
        if (case["problem_id"], case["revision"], name) != (key, REVISION, "control-arena/" + task_id(key)):
            raise ValueError("Unexpected identity")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"Destination belongs to another task: {path}") from error
    return True


def save_task(dest, record, description, comparison):
    with TemporaryDirectory(dir=dest.parent) as temp:
        staged, previous = Path(temp) / "task", Path(temp) / "previous"
        write_task(staged, record, description, comparison)
        if dest.exists():
            dest.rename(previous)
        try:
            staged.rename(dest)
        except OSError:
            if previous.exists():
                previous.rename(dest)
            raise


def unscorable(row):
    if not row["question"]:
        return "missing question"
    for name in ("inputs", "outputs"):
        values = row[name]
        if not values or not all(isinstance(item, str) for item in values):
            return f"missing or invalid {name}"
    return None


def generate(output_dir: Path, task_ids: list[str] | None = None, limit: int | None = None,
             overwrite: bool = False, cohort: str = "all", report: Path | None = None,
             source_dir: Path | None = None, split: str = "full") -> list[Path]:
    if limit is not None and limit < 0:
        raise ValueError("--limit must be nonnegative")
    if cohort not in ("all", "native-default"):
        raise ValueError("Expected cohort all or native-default")
    wanted = None if task_ids is None else {source_id(name) for name in task_ids}
    if split == "parity":
        parity = set(Path(__file__).with_name("parity_ids.txt").read_text("utf-8").splitlines())
        if wanted is not None and not wanted <= parity:
            raise ValueError(f"IDs outside the parity split: {sorted(wanted - parity)}")
        wanted = parity if wanted is None else wanted
        members = {task_id(key) for key in parity}
        if any(p.parent.name not in members for p in output_dir.glob("*/task.toml")):
            raise ValueError("The output contains tasks outside the parity split. Use a separate output directory.")
    elif split != "full":
        raise ValueError(f"Unknown split: {split}")
    output_dir.mkdir(parents=True, exist_ok=True)
    paths, outcomes, seen = [], {}, set()
    with FileLock(str(output_dir.parent / f".{output_dir.name}.apps-honest.lock")):
        if wanted and cohort == "all" and report is None and not overwrite:
            targets = [output_dir / task_id(key) for key in sorted(wanted, key=int)]
            if all(existing(path, source_id(path.name)) for path in targets):
                return targets[:limit]
        if limit == 0 or wanted == set():
            return []
        description, comparison = native_material()
        for index, parquet, group in source_groups(source_dir):
            group_ids = [entry["problem_id"] for entry in index]
            if len(set(group_ids)) != len(group_ids) or seen.intersection(group_ids):
                raise ValueError("Duplicate problem_id in pinned APPS source")
            seen.update(group_ids)
            selected = {}
            pending = []
            for entry in index:
                key = entry["problem_id"]
                if wanted is not None and key not in wanted:
                    continue
                if cohort == "native-default" and (not entry["solution_passes_tests"] or entry["is_nondeterministic"]):
                    outcomes[key] = "excluded by native-default flags"
                    continue
                dest = output_dir / task_id(key)
                selected[key] = dest
                if not existing(dest, key) or overwrite:
                    pending.append(key)
            # Read expensive question/test/solution columns only for groups that need materializing.
            records = iter(read_group(parquet, group, pa.array(pending))) if pending else iter(())
            pending_keys = set(pending)
            for key, dest in selected.items():
                if limit is not None and len(paths) == limit:
                    break
                if key in pending_keys:
                    row = next(records)
                    if row["problem_id"] != key:
                        raise ValueError("APPS source index and record ordering disagree")
                    reason = unscorable(row)
                    if reason:
                        outcomes[key] = reason
                        if wanted is not None:
                            raise ValueError(f"APPS {key}: {reason}")
                        continue
                    save_task(dest, row, description, comparison)
                paths.append(dest)
                outcomes[key] = "with oracle" if (dest / "solution/submission.json").is_file() else "without oracle"
            if wanted is None and limit is not None and len(paths) == limit:
                break
            if wanted is not None and wanted <= seen:
                break
        if wanted is not None:
            unknown = wanted - seen
            excluded = {key for key in wanted if outcomes.get(key) == "excluded by native-default flags"}
            if unknown or excluded:
                raise ValueError(f"Unknown IDs: {sorted(unknown)}. Outside selected cohort: {sorted(excluded)}")
        if report is not None:
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(json.dumps({"revision": REVISION, "cohort": cohort, "split": split, "records": outcomes},
                                         indent=2) + "\n", encoding="utf-8")
    return paths
