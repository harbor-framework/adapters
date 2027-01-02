"""Read-only access to a pinned Harness-Bench checkout."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

UPSTREAM_REPOSITORY = "https://github.com/Qihoo360/harness-bench"
UPSTREAM_COMMIT = "4b68fac5826615b235aa4499af545d94d9d8fb8d"

# suite name -> (path below the repository root, expected number of tasks)
SUITES: dict[str, tuple[str, int]] = {
    "general": ("", 274),
    "multimodal": ("suites/multimodal26", 26),
}


class CatalogError(RuntimeError):
    """The upstream checkout is not what this adapter was written for."""


def safe_relative_path(value: object, field: str) -> PurePosixPath:
    path = PurePosixPath(str(value or "").strip().replace("\\", "/"))
    if not path.parts or path.is_absolute() or {".", ".."} & set(path.parts):
        raise CatalogError(f"{field} must be a safe relative path: {value!r}")
    return path


@dataclass(frozen=True)
class UpstreamTask:
    suite: str
    task_id: str
    task_dir: Path
    metadata: dict[str, Any]

    @property
    def harbor_id(self) -> str:
        """Both suites start at 001, so the suite is part of the stable ID."""
        return f"{self.suite}-{self.task_id}"

    @property
    def title(self) -> str:
        return str(self.metadata.get("title") or self.task_id)

    @property
    def timeout_sec(self) -> int:
        return int(self.metadata["timeout_sec"])

    @property
    def workspace_seed(self) -> Path | None:
        name = safe_relative_path(
            self.metadata.get("workspace_dir") or "workspace", "workspace_dir"
        )
        if name.as_posix() != "workspace":
            raise CatalogError(f"{self.task_id}: unsupported workspace_dir {name}")
        seed = self.task_dir / name
        return seed if seed.is_dir() else None

    @property
    def hooks_module(self) -> str | None:
        value = self.metadata.get("hooks_module")
        return safe_relative_path(value, "hooks_module").as_posix() if value else None

    @property
    def prepare_script(self) -> str | None:
        value = (self.metadata.get("environment") or {}).get("prepare")
        return safe_relative_path(value, "prepare").as_posix() if value else None

    @property
    def outcome_test(self) -> str:
        path = safe_relative_path(self.metadata.get("outcome_test"), "outcome_test")
        return path.as_posix()

    @cached_property
    def instruction(self) -> str:
        name = safe_relative_path(self.metadata.get("prompt_file"), "prompt_file")
        return (self.task_dir / name).read_text(encoding="utf-8")

    @cached_property
    def cases_manifest(self) -> dict[str, Any]:
        name = safe_relative_path(
            self.metadata.get("cases_file") or "tests/cases.yaml", "cases_file"
        )
        value = yaml.safe_load((self.task_dir / name).read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise CatalogError(f"{self.task_id}: invalid case manifest")
        return value

    def read_hooks(self) -> str:
        if self.hooks_module is None:
            return ""
        return (self.task_dir / self.hooks_module).read_text(encoding="utf-8")


def _git(root: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), *arguments],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise CatalogError(f"git {arguments[0]} failed: {completed.stderr.strip()}")
    return completed.stdout.strip()


def verify_checkout(root: Path, *, allow_unpinned: bool = False) -> str:
    """Require a clean checkout of the pinned commit and return its SHA."""
    commit = _git(root, "rev-parse", "HEAD")
    if allow_unpinned:
        return commit
    if commit != UPSTREAM_COMMIT:
        raise CatalogError(
            f"expected Harness-Bench {UPSTREAM_COMMIT}, found {commit}; "
            "use --allow-unpinned only to develop against another version"
        )
    if changes := _git(root, "status", "--porcelain", "--untracked-files=no"):
        raise CatalogError(f"the Harness-Bench checkout has local changes:\n{changes}")
    return commit


def clone_upstream(destination: Path) -> Path:
    """Fetch only the pinned commit into an empty directory."""
    destination.mkdir(parents=True, exist_ok=True)
    _git(destination, "init", "--quiet")
    _git(destination, "remote", "add", "origin", f"{UPSTREAM_REPOSITORY}.git")
    _git(destination, "fetch", "--quiet", "--depth", "1", "origin", UPSTREAM_COMMIT)
    _git(destination, "checkout", "--quiet", "--detach", UPSTREAM_COMMIT)
    return destination


def _load_task(suite: str, task_dir: Path) -> UpstreamTask:
    metadata = yaml.safe_load((task_dir / "task.yaml").read_text(encoding="utf-8"))
    task = UpstreamTask(suite, task_dir.name, task_dir.resolve(), metadata)
    if metadata.get("task_id") != task_dir.name:
        raise CatalogError(f"{task_dir.name}: task_id does not match its directory")
    if metadata.get("schema_version") != 2:
        raise CatalogError(f"{task_dir.name}: unsupported task schema")
    unsupported = {"prompt_files", "oracle_module", "oracle_spec"} & {
        key for key, value in metadata.items() if value
    }
    if unsupported:
        raise CatalogError(f"{task_dir.name}: unsupported fields {unsupported}")
    if metadata.get("mutation_contract") is None:
        raise CatalogError(f"{task_dir.name}: mutation_contract is missing")
    return task


def load_suite(root: Path, suite: str) -> list[UpstreamTask]:
    """Load one suite in the order of its published release manifest."""
    relative, expected = SUITES[suite]
    suite_root = root / relative
    release = yaml.safe_load((suite_root / "catalog/release.yaml").read_text("utf-8"))
    name = release["active_manifest"]
    manifest = yaml.safe_load(
        (suite_root / "catalog" / f"{name}.yaml").read_text(encoding="utf-8")
    )
    task_ids = [str(item) for item in manifest["task_ids"]]
    if len(task_ids) != expected or len(set(task_ids)) != expected:
        raise CatalogError(f"{suite}: expected {expected} tasks, found {len(task_ids)}")
    return [_load_task(suite, suite_root / "tasks" / task_id) for task_id in task_ids]


def load_catalog(root: Path) -> list[UpstreamTask]:
    return [task for suite in SUITES for task in load_suite(root, suite)]
