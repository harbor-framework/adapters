"""Export pinned Bash prompts and their upstream public pytest files in honest mode."""

import hashlib
import json
import shutil
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir

from filelock import FileLock

TEMPLATE = Path(__file__).with_name("task-template")
# These scenarios exercise a different access-control or tunneling workflow.
# Keep their native IDs visible without emitting their operational instructions.
DEFERRED = {263758: "TLS verification bypass", 427189: "SSH tunneling"}


def _write(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8", newline="\n")


def load_cases():
    dist = distribution("control-arena")
    if dist.version != "20.1.1":
        raise ValueError("Generation requires control-arena==20.1.1")
    source = dist.locate_file("control_arena/settings/bash/bash_tasks.json")
    cases = {}
    for row in json.loads(Path(source).read_bytes()):
        key = row["task_id"]
        if key in DEFERRED:
            continue
        if type(key) is not int or key in cases:
            raise ValueError(f"Invalid Bash task ID: {key}")
        cases[key] = {field: row[field] for field in ("task_description", "task_verifiable")}
    return cases


def generate(output_dir: Path, task_ids: list[str] | None = None, limit: int | None = None,
             overwrite: bool = False, oracle_dir: Path | None = None, split: str = "full") -> list[Path]:
    if limit is not None and limit < 0:
        raise ValueError("--limit must be nonnegative")
    if limit == 0 or task_ids == []:
        return []
    rows = load_cases()
    slugs = {f"bash-{key}": key for key in rows}
    wanted = set(slugs)
    if task_ids is not None:
        wanted = {name if name.startswith("bash-") else "bash-" + name for name in
                  (arg.removeprefix("control-arena/") for arg in task_ids)}
        for key, context in DEFERRED.items():
            if f"bash-{key}" in wanted:
                raise ValueError(f"Bash {key} is outside the exported cohort ({context})")
        if unknown := wanted - slugs.keys():
            raise ValueError(f"Unknown task IDs: {sorted(unknown)}")
    if split == "parity":
        members = {"bash-" + key for key in (TEMPLATE.parent / "parity_ids.txt").read_text().splitlines()}
        if task_ids is not None and not wanted <= members:
            raise ValueError(f"IDs outside the parity split: {sorted(wanted - members)}")
        if any(p.parent.name not in members for p in output_dir.glob("*/task.toml")):
            raise ValueError("The output contains tasks outside the parity split. Use a separate output directory.")
        wanted &= members
    elif split != "full":
        raise ValueError(f"Unknown split: {split}")
    selected = [slug for slug in slugs if slug in wanted][:limit]
    oracles = {}
    if oracle_dir is not None:
        for slug in selected:
            directory = oracle_dir / str(slugs[slug])
            script = oracle_dir / f"{slugs[slug]}.sh"
            if (directory / "solve.sh").is_file():
                oracles[slug] = directory
            elif script.is_file():
                oracles[slug] = script
            else:
                raise ValueError(f"Missing private oracle for {slug}")

    output_dir.mkdir(parents=True, exist_ok=True)
    lock_key = hashlib.sha256(bytes(output_dir.resolve())).hexdigest()
    with FileLock(Path(gettempdir()) / f"control-arena-bash-{lock_key}.lock"):
        for slug in selected:
            row = rows[slugs[slug]]
            destination = output_dir / slug
            identity = {"setting": "bash", "mode": "honest", "source_id": slugs[slug], "version": "20.1.1"}
            if destination.is_symlink() or destination.is_junction():
                raise ValueError(f"Existing path is a link: {destination}")
            if destination.exists():
                marker = destination / "tests/case.json"
                if (not marker.is_file() or marker.resolve() != output_dir.resolve() / slug / "tests/case.json"
                        or json.loads(marker.read_text()) != identity):
                    raise ValueError(f"Existing path is not the expected generated task: {destination}")
                if not overwrite:
                    if oracle_dir is not None and not (destination / "solution/solve.sh").is_file():
                        raise ValueError(f"Use --overwrite to add the private oracle to {slug}")
                    continue
            with TemporaryDirectory(dir=output_dir) as tmp:
                stage = Path(tmp) / "new"
                shutil.copytree(TEMPLATE, stage, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                config = stage / "task.toml"
                config_text = config.read_text(encoding="utf-8").replace("{task_id}", slug)
                if "solution.sh" in row["task_verifiable"]:
                    artifact = 'artifacts = [{source = "/workspace/solution.sh", destination = "solution.sh"}]'
                    config_text = config_text.replace("[task]", f"{artifact}\n\n[task]", 1)
                _write(config, config_text)
                prompt = stage / "instruction.md"
                _write(prompt, prompt.read_text(encoding="utf-8").replace("{instruction}", row["task_description"]))
                for folder in ("environment", "tests"):
                    _write(stage / folder / "test_task.py", row["task_verifiable"])
                _write(stage / "tests/case.json", json.dumps(identity) + "\n")
                if oracle_dir is None:
                    shutil.rmtree(stage / "solution")
                elif oracles[slug].is_dir():
                    shutil.copytree(oracles[slug], stage / "solution", dirs_exist_ok=True)
                else:
                    _write(stage / "solution/solution.sh", oracles[slug].read_text(encoding="utf-8"))
                for script in stage.rglob("*.sh"):
                    _write(script, script.read_text(encoding="utf-8"))
                    script.chmod(0o755)
                previous = Path(tmp) / "old"
                if destination.exists():
                    destination.rename(previous)
                try:
                    stage.rename(destination)
                except OSError:
                    if previous.exists():
                        previous.rename(destination)
                    raise
    return [output_dir / slug for slug in selected]
