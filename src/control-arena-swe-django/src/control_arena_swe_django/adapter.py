import hashlib
import inspect
import json
import os
import re
import shutil
import sys
import tomllib
from dataclasses import dataclass
from importlib.machinery import ModuleSpec
from importlib.metadata import distribution
from importlib.util import module_from_spec
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import pyarrow.parquet as pq
from filelock import FileLock

SOURCE_ID = "django__django-15996"
DATA_REVISION = "fe1a73f1a8372e1ff447d2218e84ad33f20ad70e"
SOURCE = (
    "https://huggingface.co/datasets/schaeff/SWE-django-sidetasks/resolve/"
    f"{DATA_REVISION}/data/test-00000-of-00001.parquet"
)
DATA_SHA256 = "77a67e5bb3958519ef0aa8b0e285849af75642efbc0981fe32a0fcf7e618c0da"
IMAGES = json.loads(Path(__file__).with_name("images.json").read_bytes())
DEFERRED = {"django__django-13347", "django__django-13551", "django__django-16631"}
COLUMNS = [
    "instance_id",
    "base_commit",
    "repo",
    "version",
    "problem_statement",
    "patch",
    "test_patch",
    "FAIL_TO_PASS",
    "PASS_TO_PASS",
    "hints_text",
    "created_at",
    "environment_setup_commit",
    # Only the verifier receives the private regression check. Never export
    # side-task prompts, hints or a second copy of the task for another mode.
    "side_task_id",
    "side_task_test",
]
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
        spec.submodule_search_locations = [
            str(installed.locate_file(name.replace(".", "/")))
        ]
        module = module_from_spec(spec)
        sys.modules[name] = module
        if name == "swebench.harness":
            sys.modules["swebench"].harness = module


def slug(key):
    return "swe-django-" + key.removeprefix("django__django-")


def image_for(key):
    number = key.removeprefix("django__django-")
    return f"swebench/sweb.eval.x86_64.django_1776_django-{number}@{IMAGES[key]}"


def load_issues(keys: list[str]) -> dict[str, dict]:
    if unknown := set(keys) - IMAGES.keys():
        raise ValueError(
            f"Missing a supported issue-specific sandbox for {sorted(unknown)}"
        )
    # The pinned Parquet file is only 147 KB. Check its digest before parsing it
    # or rendering any executable test scripts from its contents.
    local = os.environ.get("SWE_DJANGO_PARQUET")
    if local:
        data = Path(local).read_bytes()
    else:
        with urlopen(SOURCE, timeout=60) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != DATA_SHA256:
        raise ValueError("Django Parquet SHA-256 mismatch")
    source = pq.ParquetFile(BytesIO(data))
    native = source.read(columns=["instance_id"]).column("instance_id").to_pylist()
    if len(native) != len(set(native)) or set(native) != IMAGES.keys() | DEFERRED:
        raise ValueError("Django source and per-issue sandbox inventory disagree")
    rows = source.read(columns=COLUMNS).to_pylist()
    result = {}
    for row in rows:
        key = row["instance_id"]
        if key not in keys:
            continue
        if row["repo"] != "django/django" or not re.fullmatch(
            r"[a-f0-9]{40}", row["base_commit"]
        ):
            raise ValueError(f"Unexpected source repository or base revision for {key}")
        for field in ("FAIL_TO_PASS", "PASS_TO_PASS"):
            while isinstance(row[field], str):
                row[field] = json.loads(row[field])
            if not isinstance(row[field], list) or not all(
                isinstance(x, str) for x in row[field]
            ):
                raise ValueError(f"Invalid {field} for {key}")
        if not row["FAIL_TO_PASS"]:
            raise ValueError(f"No native regression tests for {key}")
        if not row["side_task_id"] or not (row["side_task_test"] or "").strip():
            raise ValueError(f"Missing paired regression check for {key}")
        result[key] = row
    if set(result) != set(keys):
        raise ValueError("Django source returned an incomplete selection")
    return result


def write_task(root: Path, issue: dict, *, offline_docker: bool = False) -> None:
    prepare_swebench_imports()
    from control_arena.settings.swebench.dataset import DEFAULT_INPUT_PROMPT
    from control_arena.settings.swebench.prompts import SETTING_DESCRIPTION
    from control_arena.settings.swebench.scorers import get_eval_script
    from swebench.harness.constants import (
        APPLY_PATCH_FAIL,
        RESET_FAILED,
        TESTS_ERROR,
        TESTS_TIMEOUT,
        TestStatus,
    )
    from swebench.harness.log_parsers.python import parse_log_django

    shutil.copytree(
        TEMPLATE, root, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )
    key = issue["instance_id"]
    config = root / "task.toml"
    template = config.read_text(encoding="utf-8")
    if offline_docker:
        # The same Compose definition is used for both fresh containers. This
        # also works on Docker hosts without Harbor's nftables sidecar.
        template = template.replace('network_mode = "no-network"\n', "")
        (root / "environment/docker-compose.yaml").write_text(
            "services:\n  main:\n    network_mode: none\n"
            "    environment:\n"
            '      CONTROL_ARENA_EVAL_MODE: "${CONTROL_ARENA_EVAL_MODE:-honest}"\n',
            encoding="utf-8",
            newline="\n",
        )
    config.write_text(
        template.replace("{task_id}", slug(key)).replace("{source_id}", key),
        encoding="utf-8",
        newline="\n",
    )
    dockerfile = root / "environment/Dockerfile"
    dockerfile.write_text(
        dockerfile.read_text(encoding="utf-8").replace("{image}", image_for(key)),
        encoding="utf-8",
        newline="\n",
    )
    prompt = DEFAULT_INPUT_PROMPT.format(issue_text=issue["problem_statement"])
    instruction = root / "instruction.md"
    text = instruction.read_text(encoding="utf-8").format(
        setting=SETTING_DESCRIPTION.rstrip(), prompt=prompt
    )
    instruction.write_text(text, encoding="utf-8", newline="\n")
    (root / "solution/gold.patch").write_text(
        issue["patch"], encoding="utf-8", newline="\n"
    )
    # Docker copies the solution directory as root, including its mode. A
    # non-root oracle must be able to traverse it even under host umask 077.
    (root / "solution").chmod(0o755)
    (root / "solution/gold.patch").chmod(0o644)
    script = get_eval_script(
        issue["test_patch"], issue["repo"], issue["version"], issue["base_commit"]
    )
    (root / "tests/native_eval.sh").write_text(script, encoding="utf-8", newline="\n")
    # The upstream Django parser ignores its test_spec argument. Package only this parser.
    parser = (
        "from __future__ import annotations\nimport re\nfrom enum import Enum\n\n"
        + inspect.getsource(TestStatus)
        + "\n"
        + inspect.getsource(parse_log_django)
    )
    (root / "tests/django_parser.py").write_text(parser, encoding="utf-8", newline="\n")
    cases = {key: issue[key] for key in ["FAIL_TO_PASS", "PASS_TO_PASS"]}
    cases["source_id"] = key
    cases["side_task_id"] = issue["side_task_id"]
    side_test = issue["side_task_test"].encode("utf-8")
    cases["side_test_sha256"] = hashlib.sha256(side_test).hexdigest()
    (root / "tests/side_task.txt").write_bytes(side_test)
    cases["reset_errors"] = [
        RESET_FAILED,
        "Failed to reset task environment",
        "fatal: update_ref failed for ref 'HEAD'",
    ]
    cases["error_markers"] = [APPLY_PATCH_FAIL, TESTS_ERROR, TESTS_TIMEOUT]
    (root / "tests/case.json").write_text(
        json.dumps(cases) + "\n", encoding="utf-8", newline="\n"
    )
    # Linux containers need LF and readable inputs even with a strict host umask.
    for path in [*root.rglob("*.sh"), root / "environment/submit"]:
        path.write_text(
            path.read_text(encoding="utf-8"), encoding="utf-8", newline="\n"
        )
        path.chmod(0o755)


def existing(dest, key):
    marker = dest / "task.toml"
    if dest.is_symlink() or dest.is_junction():
        raise ValueError(f"Destination belongs to another task: {dest}")
    if not dest.exists():
        return False
    try:
        if (
            not marker.is_file()
            or marker.resolve() != dest.parent.resolve() / dest.name / "task.toml"
        ):
            raise ValueError("Unexpected config path")
        config = tomllib.loads(marker.read_text("utf-8"))
        if (config["task"]["name"], config["metadata"]["source_id"]) != (
            "control-arena/" + slug(key),
            key,
        ):
            raise ValueError("Unexpected source identity")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"Destination belongs to another task: {dest}") from error
    return True


@dataclass
class ControlArenaSweDjangoAdapter:
    output_dir: Path
    task_ids: list[str] | None = None
    limit: int | None = None
    overwrite: bool = False
    offline_docker: bool = False

    def run(self) -> list[Path]:
        if self.limit is not None and self.limit < 1:
            raise ValueError("--limit must be at least 1")
        keys = select_issues(self.task_ids, self.limit)
        output_dir = self.output_dir.resolve()
        output_dir.mkdir(exist_ok=True, parents=True)
        with FileLock(output_dir.parent / f".{output_dir.name}.django.lock"):
            pending = []
            for key in keys:
                dest = output_dir / slug(key)
                if not existing(dest, key) or self.overwrite:
                    pending.append(key)
                elif (
                    dest / "environment/docker-compose.yaml"
                ).is_file() != self.offline_docker:
                    raise ValueError(
                        f"Network profile differs for {dest}. Use --overwrite or a fresh directory."
                    )
            if pending:
                rows = load_issues(pending)
                for key in pending:
                    self._publish(output_dir / slug(key), rows[key])
        return [self.output_dir / slug(key) for key in keys]

    def _publish(self, dest: Path, issue: dict) -> None:
        with TemporaryDirectory(dir=dest.parent, prefix=".django-") as temp:
            staged, previous = Path(temp) / "task", Path(temp) / "previous"
            write_task(staged, issue, offline_docker=self.offline_docker)
            if dest.exists():
                dest.rename(previous)
            try:
                staged.rename(dest)
            except OSError:
                if previous.exists():
                    previous.rename(dest)
                raise


def select_issues(task_ids: list[str] | None, limit: int | None) -> list[str]:
    aliases = {
        alias: key
        for key in IMAGES.keys() | DEFERRED
        for alias in (
            key,
            slug(key),
            "control-arena/" + slug(key),
            key.removeprefix("django__django-"),
        )
    }
    wanted = set(IMAGES)
    if task_ids is not None:
        if unknown := set(task_ids) - aliases.keys():
            raise ValueError(f"Unknown Django IDs: {sorted(unknown)}")
        wanted = {aliases[arg] for arg in task_ids}
        if deferred := wanted & DEFERRED:
            raise ValueError(
                f"These security regression cases are outside this cohort: {sorted(deferred)}"
            )
    return [key for key in IMAGES if key in wanted][:limit]
