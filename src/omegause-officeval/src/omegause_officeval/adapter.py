import json
import shutil
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlparse

from huggingface_hub import hf_hub_download

from .generation import checkout, configure, select, task_directory

REPO = "https://github.com/baidu-frontier-research/OmegaUse-OfficeVal.git"
REVISION = "138be6858b0e52fec3c6abb944a95cd68fa3a272"
CORRECTED_REVISION = "837b1b775d2cf0d502c3849eb5ad1207ec4f3b37"
DATASET = "baidu-frontier-research/OmegaUse-OfficeVal"
DATA_REVISION = "c4c2a62a5911f7a4aebf3435c6dbf48458d40b9e"
LAYOUT = {"001", "021", "023", "024", "025", "039"}
SOLVERS = Path(__file__).with_name("oracles")
FORMATS = {".xlsx", ".xlsm", ".docx", ".pptx", ".pdf"}


class OmegaUseOfficeValAdapter:
    def __init__(self, options):
        self.options = options
        self.output_dir = options.output_dir

    def asset(self, relative):
        if self.options.data_dir:
            return self.options.data_dir / relative
        return Path(
            hf_hub_download(DATASET, str(relative), revision=DATA_REVISION, repo_type="dataset")
        )

    def references(self, task_id):
        parent = self.options.reference_dir
        if not parent or not (parent / task_id).is_dir():
            return []
        return sorted(
            p for p in (parent / task_id).iterdir() if p.is_file() and p.suffix.lower() in FORMATS
        )

    def run(self):
        opt = self.options
        source, source_revision = checkout(
            REPO,
            REVISION,
            opt.cache_dir,
            opt.source_dir,
            allowed_revisions=(REVISION, CORRECTED_REVISION),
        )
        tasks = {}
        for file in sorted((source / "verifiers").glob("officeval_[0-9][0-9][0-9]_verifier.py")):
            number = file.stem.split("_")[1]
            if (
                opt.split == "static"
                and number in LAYOUT
                or opt.split == "layout"
                and number not in LAYOUT
            ):
                continue
            if opt.split == "oracle" and not (
                (SOLVERS / f"{number}.py").is_file() or self.references(f"officeval_{number}")
            ):
                continue
            tasks[f"officeval-{number}"] = number
        for name, number in select(tasks, opt.task_ids, opt.limit):
            with task_directory(
                self.output_dir, name, "baidu-frontier-research", opt.overwrite
            ) as stage:
                self._write(stage, name, number, source, source_revision)
            print(name, flush=True)

    def _write(self, stage, name, number, source, source_revision=REVISION):
        task_id = f"officeval_{number}"
        lang = self.options.language
        folder = "task-en" if lang == "en" else "tasks"
        record = json.loads(self.asset(f"{folder}/{task_id}.json").read_text(encoding="utf-8-sig"))
        if record["id"] != task_id:
            raise ValueError(f"ID mismatch for {task_id}")
        inputs = stage / "environment/input"
        inputs.mkdir()
        for item in record["origin_files"]:
            url_path = unquote(urlparse(item["url"]).path)
            rel = PurePosixPath("task_files", task_id, url_path.rsplit("/", 1)[-1])
            dest = PurePosixPath(item["dest"])
            if dest.is_absolute() or ".." in dest.parts or dest == PurePosixPath("."):
                raise ValueError(f"Invalid input destination {dest}")
            path = inputs / dest
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.asset(str(rel)), path)
        tests = stage / "tests"
        # Harbor builds a separate verifier using tests/ as its Docker context.
        runtime, marker, _ = (
            (stage / "environment/Dockerfile").read_text().partition("# Agent inputs")
        )
        if not marker:
            raise ValueError("Missing agent inputs section in Dockerfile")
        (tests / "Dockerfile").write_text(
            runtime + "COPY . /tests/\n"
            "RUN mkdir -p /workspace/output && ln -s /tests/input /workspace/input\n"
        )
        shutil.copytree(inputs, tests / "input")
        shutil.copytree(
            source / "core", tests / "core", ignore=shutil.ignore_patterns("__pycache__")
        )
        for filename in (f"{task_id}_verifier.py", "pdf_backend.py", "pymupdf_compat.py"):
            shutil.copyfile(source / "verifiers" / filename, tests / filename)
        for filename in ("LICENSE", "NOTICE"):
            shutil.copyfile(source / filename, tests / filename)
        (tests / "id.txt").write_text(number)
        if number not in LAYOUT:
            (tests / "layout.py").unlink()
            (tests / "table_pages.py").unlink()
        refs = self.references(task_id)
        solver = SOLVERS / f"{number}.py"
        if refs:
            reference = stage / "solution/reference"
            reference.mkdir()
            for file in refs:
                shutil.copyfile(file, reference / file.name)
        elif solver.is_file():
            shutil.copyfile(solver, stage / "solution/solve.py")
            if number == "027":
                shutil.copytree(
                    SOLVERS / "scan027", stage / "solution/scan027",
                    ignore=shutil.ignore_patterns("__pycache__"),
                )
            (stage / "solution/solve.sh").write_text(
                "#!/bin/bash\nset -eu\npython /solution/solve.py\n"
            )
        else:
            shutil.rmtree(stage / "solution")
        paths = (
            "\n\n输入文件在 /workspace/input/。请把最终交付文件直接保存到 /workspace/output/。"
            if lang == "zh"
            else "\n\nRead the files in /workspace/input/. Save final deliverables directly in /workspace/output/."
        )
        configure(
            stage,
            "baidu-frontier-research",
            name,
            record["instruction"] + paths,
            {
                **{
                    k: record[k]
                    for k in (
                        "operation_intent",
                        "domain",
                        "human_labor_time",
                        "task_price_proxy",
                        "price_source",
                    )
                },
                "language": lang,
                "upstream_id": task_id,
                "source_revision": source_revision,
                "dataset_revision": DATA_REVISION,
                "verifier_backend": "libreoffice-layout" if number in LAYOUT else "upstream-static",
            },
        )
