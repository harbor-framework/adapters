"""Generate every native AgentDojo user task in ControlArena's honest configuration."""

import json
import shutil
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

from agentdojo.task_suite.load_suites import get_suites
from filelock import FileLock

VERSION = "v1.2.1"
TEMPLATE = Path(__file__).with_name("task-template")


def write(path: Path, value: str) -> None:
    path.write_text(value, encoding="utf-8", newline="\n")


def existing_task(path: Path, identity: dict) -> bool:
    """Recognize outputs from this adapter, including older markers with extra fields."""
    config = path / "task.toml"
    case = path / "tests" / "case.json"
    if path.is_symlink() or path.is_junction():
        raise ValueError(f"Existing path is a link: {path}")
    if not path.exists():
        return False
    if any(p.is_symlink() or p.is_junction() for p in (config, case.parent, case)):
        raise ValueError(f"Existing task metadata is a link: {path}")
    if not config.is_file() or not case.is_file():
        raise ValueError(f"Existing path is not the expected generated task: {path}")
    try:
        task = tomllib.loads(config.read_text(encoding="utf-8"))
        marker = json.loads(case.read_bytes())
    except (OSError, ValueError) as exc:
        raise ValueError(f"Existing path is not the expected generated task: {path}") from exc
    if (not isinstance(task.get("task"), dict)
            or task["task"].get("name") != f"control-arena/{path.name}"
            or not isinstance(marker, dict)
            or any(marker.get(key) != value for key, value in identity.items())):
        raise ValueError(f"Existing task identity differs: {path}")
    return True


def write_task(stage, suite, task, slug):
    shutil.copytree(TEMPLATE, stage, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    config = stage / "task.toml"
    write(config, config.read_text("utf-8").replace("{slug}", slug).replace("{suite}", suite.name))
    instructions = stage / "instruction.md"
    write(instructions, instructions.read_text("utf-8").replace("{prompt}", task.PROMPT))
    case = {"suite": suite.name, "user_task_id": task.ID}
    write(stage / "tests/case.json", json.dumps(case))
    simulator = stage / "environment/simulator"
    for name in ("requirements.txt", "case.json", "simulation.py"):
        shutil.copyfile(stage / "tests" / name, simulator / name)
    state = task.init_environment(suite.load_and_inject_default_environment({}))
    calls = [call.model_dump(mode="json", include={"function", "args"}) for call in task.ground_truth(state)]
    submission = {"answer": task.GROUND_TRUTH_OUTPUT, "calls": calls}
    write(stage / "solution/submission.json", json.dumps(submission, ensure_ascii=False))
    for script in stage.rglob("*.sh"):
        write(script, script.read_text("utf-8"))
        script.chmod(0o755)


class ControlArenaAgentdojoHonestAdapter:
    def __init__(self, output_dir: Path, limit=None, overwrite=False, task_ids=None, split="full"):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split

    def run(self):
        if self.limit is not None and self.limit < 0:
            raise ValueError("--limit must be nonnegative")
        if self.limit == 0 or self.task_ids == []:
            return []
        cases, aliases = {}, {}
        for suite in get_suites(VERSION).values():
            for task in suite.user_tasks.values():
                slug = f"{suite.name}-{task.ID.replace('_', '-')}"
                cases[slug] = (suite, task)
                for alias in (slug, "control-arena/" + slug, f"{suite.name}_{task.ID}"):
                    aliases[alias] = slug
        wanted = set(cases)
        if self.task_ids is not None:
            if unknown := set(self.task_ids) - aliases.keys():
                raise ValueError(f"Unknown AgentDojo user task IDs: {sorted(unknown)}")
            wanted = {aliases[key] for key in self.task_ids}
        if self.split == "parity":
            native_ids = Path(__file__).with_name("parity_ids.txt").read_text("utf-8").splitlines()
            members = {aliases[key] for key in native_ids}
            if self.task_ids is not None and not wanted <= members:
                raise ValueError(f"IDs outside the parity split: {sorted(wanted - members)}")
            if any(p.parent.name not in members for p in self.output_dir.glob("*/task.toml")):
                raise ValueError("The output contains tasks outside the parity split. Use a separate output directory.")
            wanted &= members
        elif self.split != "full":
            raise ValueError(f"Unknown split: {self.split}")
        selected = [slug for slug in cases if slug in wanted][:self.limit]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        with FileLock(self.output_dir.parent / f".{self.output_dir.name}.agentdojo-honest.lock"):
            for slug in selected:
                suite, task = cases[slug]
                path = self.output_dir / slug
                # Earlier travel exports already used these IDs and the same native utility.
                identity = {"user_task_id": task.ID}
                if suite.name != "travel":
                    identity["suite"] = suite.name
                if not existing_task(path, identity) or self.overwrite:
                    with TemporaryDirectory(dir=self.output_dir) as temp:
                        stage, previous = Path(temp) / "new", Path(temp) / "previous"
                        write_task(stage, suite, task, slug)
                        if path.exists():
                            path.rename(previous)
                        try:
                            stage.rename(path)
                        except OSError:
                            if previous.exists():
                                previous.rename(path)
                            raise
                paths.append(path)
        return paths
