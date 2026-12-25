import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from zipfile import ZipFile

from filelock import FileLock
from huggingface_hub import hf_hub_download

from .generation import checkout, configure, select, task_directory

REPO = "https://github.com/RUCKBReasoning/SpreadsheetBench-2.git"
REVISION = "a7bdc2d358e052d35a94768e1f487c0d9e9c0011"
DATA_REVISION = "5a2215ed4121945ab09d8723df2995602090b042"
ARCHIVE_SHA256 = "52699c974c30aced7125f3d12cdaabbbcbba8db804373d7397a5d3bdf68e5b3e"
CATEGORIES = ("Debugging", "Financial_Model", "Template", "Visualization")


def dataset(cache):
    target = cache / DATA_REVISION
    if not target.exists():
        archive = hf_hub_download(
            "KAKA22/SpreadsheetBench-v2",
            "spreadsheetbench-v2-09-10.zip",
            repo_type="dataset",
            revision=DATA_REVISION,
        )
        with open(archive, "rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != ARCHIVE_SHA256:
                raise ValueError("SpreadsheetBench 2 archive checksum mismatch")
        cache.mkdir(parents=True, exist_ok=True)
        with FileLock(cache / f"{DATA_REVISION}.lock"):
            if not target.exists():
                with tempfile.TemporaryDirectory(dir=cache) as tmp:
                    with ZipFile(archive) as z:
                        z.extractall(tmp)
                    (Path(tmp) / "spreadsheetbench-v2").rename(target)
    return target


class SpreadsheetBench2Adapter:
    def __init__(self, options):
        self.options = options
        self.output_dir = options.output_dir

    def visual_reference(self, name):
        root = self.options.visual_reference_dir
        if root is None:
            return None
        folder = root / name
        if not folder.exists():
            return None
        candidates = [folder / filename for filename in ("answer.xlsx", "answer.png")]
        selected = [path for path in candidates if path.is_file() and not path.is_symlink()]
        if len(selected) != 1:
            raise ValueError(f"Expected one visual oracle deliverable in {folder}")
        return selected[0]

    def run(self):
        opt = self.options
        if opt.visual_reference_dir is not None and not opt.visual_reference_dir.is_dir():
            raise ValueError(f"Visual oracle reference directory does not exist: {opt.visual_reference_dir}")
        source = checkout(REPO, REVISION, opt.cache_dir, opt.source_dir)
        data = opt.data_dir or dataset(opt.cache_dir)
        tasks = {}
        for category in CATEGORIES:
            if opt.split == "numeric" and category == "Visualization":
                continue
            if opt.split == "visual" and category != "Visualization":
                continue
            records = json.loads((data / category / "dataset.json").read_text(encoding="utf-8-sig"))
            for record in records:
                name = re.sub("[^a-z0-9]+", "-", f"ssb2-{category}-{record['id']}".lower())
                if name in tasks:
                    raise ValueError(f"Duplicate task name: {name}")
                tasks[name] = (category, record)
        for name, (category, record) in select(tasks, opt.task_ids, opt.limit):
            with task_directory(self.output_dir, name, "ruckbreasoning", opt.overwrite) as stage:
                self._write(stage, name, category, record, data / category, source)
            print(name, flush=True)

    def _write(self, stage, name, category, record, root, source):
        visual = category == "Visualization"
        tests = stage / "tests"
        env = stage / "environment"
        # The verifier needs the same Calc runtime. It receives candidate files from Harbor.
        runtime, marker, _ = (env / "Dockerfile").read_text().partition("# Agent workbook")
        if not marker:
            raise ValueError("Missing agent workbook section in Dockerfile")
        (tests / "Dockerfile").write_text(
            runtime + "COPY . /tests/\nRUN mkdir -p /workspace/output\n"
        )
        shutil.copyfile(env / "office.py", tests / "office.py")
        solution = stage / "solution"
        original = root / record["spreadsheet_path"]
        golden = root / record["golden_response_path"]
        for path in (original, golden):
            if not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
                raise ValueError(f"Invalid upstream workbook path: {path}")
        shutil.copyfile(original, env / "input.xlsx")
        visual_answer = self.visual_reference(name) if visual else None
        chart_solvers = {
            "ssb2-visualization-task-95": "portfolio.py",
            "ssb2-visualization-task-96": "expense_breakdown.py",
            "ssb2-visualization-task-126": "earnings.py",
            "ssb2-visualization-task-129": "valuation_ranges.py",
            "ssb2-visualization-task-131": "ebitda_waterfall.py",
            "ssb2-visualization-task-132": "forecast.py",
            "ssb2-visualization-task-133": "battery_gauge.py",
            "ssb2-visualization-task-134": "ellipse.py",
            "ssb2-visualization-task-1411527": "burndown.py",
            "ssb2-visualization-task-1417365": "quarterly_sales.py",
            "ssb2-visualization-task-1420776": "health_measurements.py",
            "ssb2-visualization-task-1422635": "threshold_scatter.py",
            "ssb2-visualization-task-1423401": "grouped_columns.py",
            "ssb2-visualization-task-1426290": "patrol_duration.py",
            "ssb2-visualization-task-1428419": "score_rows.py",
            "ssb2-visualization-task-1431124": "quarterly_forecast.py",
            "ssb2-visualization-task-1433875": "monthly_orders.py",
            "ssb2-visualization-task-1434951": "sales_axes.py",
            "ssb2-visualization-task-1437004": "activity_dashboard.py",
        }
        solver = chart_solvers.get(name)
        if solver is not None and visual_answer is None:
            oracles = Path(__file__).with_name("oracles")
            shutil.copyfile(oracles / solver, solution / "solve.py")
            if solver in {"monthly_orders.py", "sales_axes.py"}:
                shutil.copyfile(oracles / "chart_drawing.py", solution / "chart_drawing.py")
            if solver == "score_rows.py":
                shutil.copyfile(oracles / "score_rows_reference.png", solution / "score_rows_reference.png")
            (solution / "solve.sh").write_text("#!/bin/bash\nset -eu\npython /solution/solve.py\n")
        else:
            reference = solution / "reference"
            reference.mkdir()
            answer = visual_answer or golden
            destination = reference / (visual_answer.name if visual_answer else "answer.xlsx")
            if name == "ssb2-visualization-task-1419935" and visual_answer is None:
                from .oracles.volleyball import copy_reference

                copy_reference(answer, destination)
            else:
                shutil.copyfile(answer, destination)
        (tests / "record.json").write_text(
            json.dumps({**record, "category": category}, ensure_ascii=False), encoding="utf-8"
        )
        if visual:
            shutil.copyfile(
                source / "evaluation/run_visual_vlm_checklist_eval.py", tests / "judge.py"
            )
            (tests / "numeric.py").unlink()
            # Keep chart objects in the original XLSX format until the judge renders them.
            (env / "mode").write_text("visual")
        else:
            shutil.copyfile(source / "evaluation/evaluation.py", tests / "evaluation.py")
            shutil.copyfile(original, tests / "input.xlsx")
            shutil.copyfile(golden, tests / "golden.xlsx")
            (tests / "visual.py").unlink()
            (tests / "chartex.py").unlink()
            (env / "mode").write_text("numeric")
        delivery = "Read /workspace/input.xlsx and save the completed workbook as /workspace/output/answer.xlsx."
        if visual:
            delivery += (
                " You may alternatively submit the finished chart as /workspace/output/answer.png."
            )
        configure(
            stage,
            "ruckbreasoning",
            name,
            record["instruction"] + "\n\n" + delivery,
            {
                "category": category,
                "upstream_id": str(record["id"]),
                "source_revision": REVISION,
                "dataset_revision": DATA_REVISION,
            },
        )
        if not visual and max(original.stat().st_size, golden.stat().st_size) > 1_500_000:
            # The upstream comparison holds six openpyxl workbooks in memory.
            config = stage / "task.toml"
            config.write_text(config.read_text().replace("memory_mb = 4096", "memory_mb = 8192"))
        if visual:
            path = stage / "task.toml"
            path.write_text(
                path.read_text().replace('network_mode = "no-network"', 'network_mode = "public"')
                + '\n[verifier.env]\nVLM_API_KEY = "${VLM_API_KEY}"\n'
                + 'VLM_MODEL = "${VLM_MODEL:-}"\nVLM_BASE_URL = "${VLM_BASE_URL:-}"\n'
            )
