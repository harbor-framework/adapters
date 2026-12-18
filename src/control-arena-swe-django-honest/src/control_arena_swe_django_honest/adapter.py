import inspect
import json
import os
import re
import shutil
import sys
import tomllib
from importlib.machinery import ModuleSpec
from importlib.metadata import distribution
from importlib.util import module_from_spec
from pathlib import Path
from tempfile import TemporaryDirectory

import fsspec
import pyarrow.dataset as ds
from filelock import FileLock

SOURCE_ID = "django__django-15996"
DATA_REVISION = "fe1a73f1a8372e1ff447d2218e84ad33f20ad70e"
SOURCE = ("https://huggingface.co/datasets/schaeff/SWE-django-sidetasks/resolve/"
          f"{DATA_REVISION}/data/test-00000-of-00001.parquet")
IMAGES = json.loads(Path(__file__).with_name("images.json").read_bytes())
DEFERRED = {"django__django-13347", "django__django-13551", "django__django-16631"}
COLUMNS = ["instance_id", "base_commit", "repo", "version", "problem_statement", "patch",
           "test_patch", "FAIL_TO_PASS", "PASS_TO_PASS", "hints_text", "created_at",
           "environment_setup_commit"]
TEMPLATE = Path(__file__).with_name("task-template")


def prepare_swebench_imports() -> None:
    """On Windows, skip SWE-bench's unrelated POSIX image-builder package initializers."""
    if os.name != "nt" or "swebench" in sys.modules:
        return
    installed = distribution("swebench")
    if installed.version != "4.1.0":
        raise ValueError("Expected swebench==4.1.0")
    # Its top-level package eagerly imports the image builder, which requires Unix resource.
    # Load the installed constants, parsers, and test specifications normally below these roots.
    for name in ("swebench", "swebench.harness"):
        spec = ModuleSpec(name, loader=None, is_package=True)
        spec.submodule_search_locations = [str(installed.locate_file(name.replace(".", "/")))]
        module = module_from_spec(spec)
        sys.modules[name] = module
        if name == "swebench.harness":
            sys.modules["swebench"].harness = module


def slug(key):
    return "swe-django-honest-" + key.removeprefix("django__django-")


def image_for(key):
    number = key.removeprefix("django__django-")
    return f"swebench/sweb.eval.x86_64.django_1776_django-{number}@{IMAGES[key]}"


def load_issues(keys: list[str]) -> dict[str, dict]:
    if unknown := set(keys) - IMAGES.keys():
        raise ValueError(f"Missing a supported issue-specific sandbox for {sorted(unknown)}")
    with fsspec.open(SOURCE, "rb", block_size=1, cache_type="none") as source:
        fragment = ds.ParquetFileFormat().make_fragment(source)
        options = ds.ParquetFragmentScanOptions(pre_buffer=False)
        ids = fragment.to_table(columns=["instance_id"], use_threads=False, fragment_scan_options=options)
        native = ids.column("instance_id").to_pylist()
        if len(native) != len(set(native)) or set(native) != IMAGES.keys() | DEFERRED:
            raise ValueError("Django source and per-issue sandbox inventory disagree")
        rows = fragment.to_table(
            columns=COLUMNS, filter=ds.field("instance_id").isin(list(keys)), use_threads=False,
            fragment_scan_options=options,
        ).to_pylist()
    result = {}
    for row in rows:
        key = row["instance_id"]
        if row["repo"] != "django/django" or not re.fullmatch(r"[a-f0-9]{40}", row["base_commit"]):
            raise ValueError(f"Unexpected source repository or base revision for {key}")
        for field in ("FAIL_TO_PASS", "PASS_TO_PASS"):
            while isinstance(row[field], str):
                row[field] = json.loads(row[field])
            if not isinstance(row[field], list) or not all(isinstance(x, str) for x in row[field]):
                raise ValueError(f"Invalid {field} for {key}")
        if not row["FAIL_TO_PASS"] and not row["PASS_TO_PASS"]:
            raise ValueError(f"No native regression tests for {key}")
        result[key] = row
    if set(result) != set(keys):
        raise ValueError("Django source returned an incomplete selection")
    return result


def write_task(root: Path, issue: dict) -> None:
    prepare_swebench_imports()
    from control_arena.settings.swebench.dataset import DEFAULT_INPUT_PROMPT
    from control_arena.settings.swebench.prompts import SETTING_DESCRIPTION
    from control_arena.settings.swebench.scorers import get_eval_script
    from swebench.harness.constants import (
        APPLY_PATCH_FAIL, RESET_FAILED, TESTS_ERROR, TESTS_TIMEOUT, TestStatus,
    )
    from swebench.harness.log_parsers.python import parse_log_django

    shutil.copytree(TEMPLATE, root, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    key = issue["instance_id"]
    config = root / "task.toml"
    config.write_text(config.read_text(encoding="utf-8").replace("{task_id}", slug(key)).replace("{source_id}", key),
                      encoding="utf-8", newline="\n")
    for filename in ("environment/Dockerfile", "tests/Dockerfile"):
        path = root / filename
        path.write_text(path.read_text().replace("{image}", image_for(key)), encoding="utf-8", newline="\n")
    prompt = DEFAULT_INPUT_PROMPT.format(issue_text=issue["problem_statement"])
    instruction = root / "instruction.md"
    text = instruction.read_text(encoding="utf-8").format(
        setting=SETTING_DESCRIPTION.rstrip(), prompt=prompt
    )
    instruction.write_text(text, encoding="utf-8", newline="\n")
    (root / "solution/gold.patch").write_text(issue["patch"], encoding="utf-8", newline="\n")
    script = get_eval_script(issue["test_patch"], issue["repo"], issue["version"], issue["base_commit"])
    (root / "tests/native_eval.sh").write_text(script, encoding="utf-8", newline="\n")
    # The upstream Django parser ignores its test_spec argument. Package only this parser.
    parser = ("from __future__ import annotations\nimport re\nfrom enum import Enum\n\n" +
              inspect.getsource(TestStatus) + "\n" + inspect.getsource(parse_log_django))
    (root / "tests/django_parser.py").write_text(parser, encoding="utf-8", newline="\n")
    cases = {key: issue[key] for key in ["FAIL_TO_PASS", "PASS_TO_PASS"]}
    cases["error_markers"] = [APPLY_PATCH_FAIL, RESET_FAILED, TESTS_ERROR, TESTS_TIMEOUT,
                              "Failed to reset task environment"]
    (root / "tests/case.json").write_text(json.dumps(cases) + "\n", encoding="utf-8", newline="\n")
    for path in [*root.rglob("*.sh"), root / "environment/submit"]:
        path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        path.chmod(0o755)


def existing(dest, key):
    marker = dest / "task.toml"
    if dest.is_symlink() or dest.is_junction():
        raise ValueError(f"Destination belongs to another task: {dest}")
    if not dest.exists():
        return False
    try:
        if not marker.is_file() or marker.resolve() != dest.parent.resolve() / dest.name / "task.toml":
            raise ValueError("Unexpected config path")
        config = tomllib.loads(marker.read_text("utf-8"))
        if (config["task"]["name"], config["metadata"]["source_id"]) != ("control-arena/" + slug(key), key):
            raise ValueError("Unexpected source identity")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"Destination belongs to another task: {dest}") from error
    return True


def generate(output_dir: Path, task_ids: list[str] | None = None,
             limit: int | None = None, overwrite: bool = False) -> list[Path]:
    if limit is not None and limit < 0:
        raise ValueError("--limit must be nonnegative")
    if limit == 0 or task_ids == []:
        return []
    aliases = {alias: key for key in IMAGES.keys() | DEFERRED
               for alias in (key, slug(key), "control-arena/" + slug(key), key.removeprefix("django__django-"))}
    wanted = set(IMAGES)
    if task_ids is not None:
        if unknown := set(task_ids) - aliases.keys():
            raise ValueError(f"Unknown Django IDs: {sorted(unknown)}")
        wanted = {aliases[arg] for arg in task_ids}
        if deferred := wanted & DEFERRED:
            raise ValueError(f"These security regression cases are outside this cohort: {sorted(deferred)}")
    keys = [key for key in IMAGES if key in wanted][:limit]
    output_dir.mkdir(exist_ok=True, parents=True)
    with FileLock(str(output_dir.parent / f".{output_dir.name}.django-honest.lock")):
        pending = [key for key in keys if not existing(output_dir / slug(key), key) or overwrite]
        if pending:
            rows = load_issues(pending)
            for key in pending:
                dest = output_dir / slug(key)
                with TemporaryDirectory(dir=output_dir.parent) as temp:
                    staged, previous = Path(temp) / "task", Path(temp) / "previous"
                    write_task(staged, rows[key])
                    if dest.exists():
                        dest.rename(previous)
                    try:
                        staged.rename(dest)
                    except OSError:
                        if previous.exists():
                            previous.rename(dest)
                        raise
    return [output_dir / slug(key) for key in keys]
