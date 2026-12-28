"""Generate TaxCalcBench TY2025 tasks from the pinned upstream release."""

import json
import shutil
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory

from lxml import etree

REPO = "https://github.com/column-tax/tax-calc-bench"
PIN = "03afd844ed327e257817257190cfef84d5c97de1"
LINK = f"{REPO}/tree/{PIN}"
DATA = "tax_calc_bench/ty25/test_data"
TEMPLATE = Path(__file__).with_name("task-template")
NOTICES = ("LICENSE", "CANARY.txt")
MODULES = (
    "config",
    "data_classes",
    "ty25_prompt",
    "ty25_scoring",
    "tax_return_evaluator",
)


def snapshot(root: Path, source: Path | None) -> None:
    """Export the pinned files, excluding historical results and working tree edits."""
    if source is None:
        source = root / "repo"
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
    modules = [f"tax_calc_bench/{module}.py" for module in MODULES]
    with (root / "inputs.tar").open("w+b") as archive:
        subprocess.run(
            [
                "git",
                "--no-replace-objects",
                "-C",
                source.resolve(),
                "archive",
                PIN,
                DATA,
                *NOTICES,
                *modules,
            ],
            stdout=archive,
            check=True,
        )
        archive.seek(0)
        with tarfile.open(fileobj=archive) as files:
            files.extractall(root, filter="data")


def load_upstream(root: Path):
    """Use an isolated package name for the pinned prompt and scoring code."""
    package = root / "_taxcalcbench_03afd84"
    package.mkdir()
    (package / "__init__.py").touch()
    for module in MODULES:
        (root / "tax_calc_bench" / f"{module}.py").rename(package / f"{module}.py")
    sys.path.insert(0, str(root))
    try:
        from _taxcalcbench_03afd84 import ty25_prompt, ty25_scoring
        from _taxcalcbench_03afd84.tax_return_evaluator import TaxReturnEvaluator
    finally:
        sys.path.pop(0)
    return ty25_prompt, ty25_scoring, TaxReturnEvaluator()


def task_config(hub_release: bool, **values: str) -> str:
    config = Template((TEMPLATE / "task.toml").read_text()).substitute(
        link=LINK, **values
    )
    if not hub_release:
        return config
    # Preserve original package metadata for the published 1.0.0 digests.
    return "".join(
        'version = "1.0.0"\n'
        if line.startswith("authors =")
        else 'schema_version = "1.4"\n'
        if line.startswith("schema_version =")
        else line
        for line in config.splitlines(keepends=True)
    )


def render(task: Path, name: str, **values: str) -> None:
    text = (TEMPLATE / name).read_text().format(**values)
    (task / name).write_text(text)


class TaxCalcBenchTY2025Adapter:
    def __init__(
        self,
        output_dir: Path,
        *,
        source_dir: Path | None = None,
        overwrite: bool = False,
        limit: int | None = None,
        task_ids: list[str] | None = None,
        hub_release: bool = False,
    ):
        self.output_dir = output_dir
        self.source_dir = source_dir
        self.overwrite = overwrite
        self.limit = limit
        self.task_ids = task_ids
        self.hub_release = hub_release

    def run(self) -> None:
        if self.limit is not None and self.limit < 1:
            raise ValueError("--limit must be positive")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot(root, self.source_dir)
            cases = {f"taxcalcbench-{p.name}": p for p in (root / DATA).iterdir()}
            if len(cases) != 50:
                raise ValueError("Unexpected TY2025 case count")
            selected = set(self.task_ids or cases)
            unknown = selected.difference(cases)
            if unknown:
                raise ValueError(f"Unknown task IDs: {sorted(unknown)}")
            prompt, scoring, evaluator = load_upstream(root)
            self.output_dir.mkdir(parents=True, exist_ok=True)
            for slug in sorted(selected)[: self.limit]:
                dest = self.output_dir / slug
                if dest.is_symlink():
                    raise ValueError(f"Refusing to write through symlink: {dest}")
                if dest.exists():
                    if not self.overwrite:
                        continue
                    config = dest / "task.toml"
                    if (
                        not config.is_file()
                        or tomllib.loads(config.read_text()).get("task", {}).get("name")
                        != f"chenyuan99/{slug}"
                    ):
                        raise ValueError(
                            f"Refusing to replace unrelated directory: {dest}"
                        )
                task = root / slug
                self._generate(root, task, cases[slug], prompt, scoring, evaluator)
                if dest.exists():
                    shutil.rmtree(dest)
                shutil.move(task, dest)
                print(f"Generated {slug}")

    def _generate(
        self, root: Path, task: Path, case: Path, prompt, scoring, evaluator
    ) -> None:
        jurisdiction = case.name.split("-")[1]
        form = prompt.JURISDICTION_FORM_NAMES[jurisdiction]
        inputs = case / "input"
        pdfs = sorted(inputs.glob("*.pdf"))
        supplemental = inputs / "remaining_data.json"
        if not pdfs or set(inputs.iterdir()) != {*pdfs, supplemental}:
            raise ValueError(f"Unexpected inputs in {case.name}")
        text = prompt.build_ty25_tax_return_prompt(
            jurisdiction, supplemental.read_text(), [p.name for p in pdfs], case.name
        )
        notice = (root / "CANARY.txt").read_text()
        xml = (case / "output.xml").read_text()
        markers = [line for line in notice.splitlines() if "GUID" in line]
        if len(markers) != 2 or not all(line in xml for line in markers):
            raise ValueError(f"Missing upstream notices for {case.name}")
        tree = etree.fromstring(
            xml.encode(), parser=etree.XMLParser(resolve_entities=False)
        )
        fields = scoring.get_ty25_scoring_fields(jurisdiction)
        expected = {
            field.label: evaluator.parse_xml_value(tree, field.xpath)
            for field in fields
        }
        if (
            len(expected) != len(fields)
            or not any(expected.values())
            or not all(k in text for k in expected)
        ):
            raise ValueError(f"Invalid reference for {case.name}")
        rows = "\n".join(
            f"{label} | Reference value | {value:.15g}"
            for label, value in expected.items()
        )
        shutil.copytree(
            TEMPLATE, task, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
        )
        (task / "task.toml").write_text(
            task_config(
                self.hub_release,
                slug=task.name,
                case=case.name,
                jurisdiction=jurisdiction,
                form=form,
            )
        )
        render(
            task,
            "README.md",
            case=case.name,
            link=LINK,
            pin=PIN,
            notice=notice,
            license=(root / "LICENSE").read_text().rstrip(),
        )
        render(task, "instruction.md", notice=notice, prompt=text)
        render(task, "solution/solve.sh", rows=rows)
        shutil.copytree(inputs, task / "environment/input")
        (task / "tests/expected.json").write_text(json.dumps(expected, indent=2) + "\n")
        for folder in ("environment", "tests", "solution"):
            for file in NOTICES:
                shutil.copyfile(root / file, task / folder / file)
