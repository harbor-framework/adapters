"""Generate the original 51 TY2024 tasks without executing upstream code."""

import ast
import io
import json
import shutil
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

REPO = "https://github.com/column-tax/tax-calc-bench"
PIN = "03afd844ed327e257817257190cfef84d5c97de1"
LINK = f"{REPO}/tree/{PIN}"
TEMPLATE = Path(__file__).with_name("task-template")
DATA = "tax_calc_bench/ty24/test_data"
PROMPT = "tax_calc_bench/ty24_prompt.py"
SCORER = "tax_calc_bench/tax_return_evaluator.py"
NOTICES = ("LICENSE", "CANARY.txt")


def snapshot(destination: Path, source: Path | None) -> None:
    """Read only the pinned Git objects, ignoring any working tree edits."""
    if source is None:
        source = destination / "repo"
        subprocess.run(["git", "init", "-q", source], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                source,
                "fetch",
                "-q",
                "--depth=1",
                "--filter=blob:none",
                REPO,
                PIN,
            ],
            check=True,
        )
    archive = subprocess.check_output(
        ["git", "-C", source.resolve(), "archive", PIN, DATA, PROMPT, SCORER, *NOTICES]
    )
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        files.extractall(destination, filter="data")


def literal(path: Path, name: str):
    """Read the original prompt or line map as a Python literal."""
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            if isinstance(target, ast.Name) and target.id == name:
                return ast.literal_eval(node.value)
    raise ValueError(f"Missing {name} in {path}")


def render(task: Path, file: str, **values) -> None:
    (task / file).write_text((TEMPLATE / file).read_text().format(**values))


def generate(
    task: Path, number: int, case: Path, root: Path, prompt: str, lines: dict[str, str]
) -> None:
    notice = (root / "CANARY.txt").read_text()
    xml = (case / "output.xml").read_text()
    canaries = [line for line in notice.splitlines() if "GUID" in line]
    if len(canaries) != 2 or not all(line in xml for line in canaries):
        raise ValueError(f"Missing benchmark canaries in {case.name}")
    tree = ElementTree.fromstring(xml)
    # The 19 pinned TY24 paths are simple absolute paths. Missing fields score as zero.
    expected = {
        label: float(tree.findtext(xpath.removeprefix("/Return/")) or 0)
        for label, xpath in lines.items()
    }
    if not any(expected.values()):
        raise ValueError(f"Empty reference for {case.name}")
    rows = "\n".join(
        f"{label} | Reference value | {value:g}" for label, value in expected.items()
    )

    shutil.copytree(
        TEMPLATE, task, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )
    render(task, "task.toml", slug=task.name, number=number, link=LINK, case=case.name)
    render(task, "instruction.md", notice=notice, prompt=prompt)
    render(task, "solution/solve.sh", rows=rows)
    shutil.copyfile(case / "input.json", task / "environment/input.json")
    (task / "tests/expected.json").write_text(json.dumps(expected, indent=2) + "\n")
    for directory in ("environment", "tests", "solution"):
        for filename in NOTICES:
            shutil.copyfile(root / filename, task / directory / filename)
    render(
        task,
        "README.md",
        case=case.name,
        link=LINK,
        pin=PIN,
        notice=notice,
        license=(root / "LICENSE").read_text().rstrip(),
    )


class TaxCalcBenchTY2024Adapter:
    def __init__(
        self,
        output_dir: Path,
        *,
        source_dir: Path | None = None,
        overwrite: bool = False,
        limit: int | None = None,
        task_ids: list[str] | None = None,
    ):
        self.output_dir = output_dir
        self.source_dir = source_dir
        self.overwrite = overwrite
        self.limit = limit
        self.task_ids = task_ids

    def run(self) -> None:
        if self.limit is not None and self.limit < 1:
            raise ValueError("--limit must be positive")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot(root, self.source_dir)
            prompt = literal(root / PROMPT, "TAX_RETURN_GENERATION_PROMPT").format(
                tax_year="2024",
                tool_use_hint="",
                input_data="Read the synthetic taxpayer data in /app/input.json.",
            )
            lines = literal(root / SCORER, "LINES_TO_XPATH_VALUES")
            cases = sorted((root / DATA).iterdir())
            if (
                len(cases) != 51
                or len(lines) != 19
                or not all(k in prompt for k in lines)
            ):
                raise ValueError("Unexpected TY2024 case set or line map")
            tasks = {
                f"taxcalcbench-ty24-{i:03d}": (i, case)
                for i, case in enumerate(cases, 1)
            }
            selected = set(self.task_ids) if self.task_ids else set(tasks)
            unknown = selected.difference(tasks)
            if unknown:
                raise ValueError(f"Unknown task IDs: {sorted(unknown)}")
            self.output_dir.mkdir(parents=True, exist_ok=True)
            for slug in sorted(selected)[: self.limit]:
                task = self.output_dir / slug
                if task.is_symlink():
                    raise ValueError(f"Refusing to write through symlink: {task}")
                if task.exists() and not self.overwrite:
                    continue
                number, case = tasks[slug]
                generate(root / slug, number, case, root, prompt, lines)
                if task.exists():
                    config = task / "task.toml"
                    if (
                        not config.is_file()
                        or f'name = "chenyuan99/{slug}"' not in config.read_text()
                    ):
                        raise ValueError(
                            f"Refusing to replace unrelated directory: {task}"
                        )
                    shutil.rmtree(task)
                shutil.move(root / slug, task)
                print(f"Generated {slug} ({case.name})")
