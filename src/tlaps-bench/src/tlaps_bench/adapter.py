"""Generate Harbor tasks from the TLAPS-Bench module corpus."""

import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import urllib.request
from dataclasses import dataclass
from pathlib import Path

REVISION = "39b334f93981b359da8388a7422cc736f26368f6"
ARCHIVE_URL = f"https://codeload.github.com/specular-org/TLAPS-Bench/tar.gz/{REVISION}"
ARCHIVE_SHA256 = "333ae9e9c2c2b35cd6be71a2ec505c19494dbb46353d9937e8e8238ab27de36f"
PROOFS_URL = (
    "https://raw.githubusercontent.com/specular-org/tlaps-bench-website/"
    "b940d58ecdd379a612793648ae14bf0f6dca636b/proofs"
)
PACKAGE = Path(__file__).resolve().parent
TEMPLATE = PACKAGE / "task-template"
SPLITS = ("current", "next", "retired", "all", "verified", "parity")
# One current module at each distinct target count (1, 2, 5, 6, 9, 15).
PARITY_IDS = {
    "CahillSSI/CahillSerializability.tla",
    "ivy_examples_tlb/ivy_examples_tlb.tla",
    "OpenAddressing/OpenAddressing.tla",
    "HashicorpRaft/HashicorpRaft.tla",
    "ZooKeeper/Zab.tla",
    "tlaplus_examples_FlashProtocol/FlashWithMutex.tla",
}


def download(url: str, sha256: str) -> bytes:
    with urllib.request.urlopen(url, timeout=90) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(f"Checksum mismatch for {url}")
    return data


def snapshot(directory: Path, repo_path: Path | None) -> Path:
    if repo_path is None:
        archive = download(ARCHIVE_URL, ARCHIVE_SHA256)
    else:
        # Export the pinned commit, independent of the checkout's current branch
        # and uncommitted changes. Never include credentials or submodules.
        archive = subprocess.check_output(
            ["git", "-C", str(repo_path), "archive", "--prefix=bench/", REVISION]
        )
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(directory, filter="data")
    (root,) = directory.iterdir()
    return root


@dataclass
class Module:
    spec_id: str
    split: str
    context: list[str]
    policy: dict
    instruction: str
    solution: str | None
    bundle: str | None
    in_catalog: bool
    helper_steps: dict[str, str] | None = None

    @property
    def slug(self) -> str:
        path = Path(self.spec_id).with_suffix("")
        if path.name == path.parent.name:
            path = path.parent
        name = re.sub("[^a-z0-9]+", "-", str(path).lower()).strip("-")
        slug = f"tlaps-bench-{name}"
        if len(slug) > 63:
            digest = hashlib.sha256(self.spec_id.encode()).hexdigest()[:8]
            slug = f"{slug[:54].rstrip('-')}-{digest}"
        return slug

    @property
    def has_oracle(self) -> bool:
        return self.solution is not None or self.in_catalog

    def reference(self) -> str | None:
        if self.solution is not None or self.bundle is None:
            return self.solution
        proof = json.loads(download(f"{PROOFS_URL}/{self.bundle}.json", self.bundle))
        source = proof["source"]
        if (
            proof["specId"] != self.spec_id
            or hashlib.sha256(source.encode()).hexdigest() != proof["sourceSha256"]
        ):
            raise ValueError(f"Mismatched public proof for {self.spec_id}")
        if not self.helper_steps:
            return source
        # Only refine proof steps inside named helper lemmas of the checked
        # bundle. Line numbers are one-based and refer to the original file.
        allowed = {
            number
            for unit in proof["units"].values()
            if unit["kind"] == "helper"
            for number in unit["proofLines"]
        }
        lines = source.splitlines(keepends=True)
        for key, edit in self.helper_steps.items():
            number = int(key)
            if number not in allowed:
                raise ValueError(f"Expected a helper proof in {self.spec_id}:{key}")
            if edit.endswith(".tla"):
                lines[number - 1] = (PACKAGE / "helpers" / edit).read_text()
            else:
                # Request a particular prover for this original justification.
                lines[number - 1], count = re.subn(
                    r"^(\s*BY (?:ONLY )?)", rf"\g<1>{edit}, ", lines[number - 1]
                )
                if count != 1:
                    raise ValueError(f"Expected a BY step in {self.spec_id}:{key}")
        return "".join(lines)


def select(
    modules: list[Module], split: str, task_ids: list[str] | None
) -> list[Module]:
    if len({m.slug for m in modules}) != len(modules):
        raise ValueError("Duplicate Harbor task names")
    if split == "verified":
        # Keep this cohort reproducible even if an external run directory
        # supplies additional (possibly incomplete) candidate solutions.
        modules = [m for m in modules if m.in_catalog]
    elif split == "parity":
        modules = [m for m in modules if m.spec_id in PARITY_IDS]
    elif split != "all":
        modules = [m for m in modules if m.split == split]
    if task_ids:
        aliases = {
            key: module
            for module in modules
            for key in (module.spec_id, module.slug, f"specular-org/{module.slug}")
        }
        if missing := set(task_ids) - aliases.keys():
            raise ValueError(f"Unknown tasks in {split}: {', '.join(sorted(missing))}")
        requested = {aliases[key].spec_id for key in task_ids}
        modules = [m for m in modules if m.spec_id in requested]
    if not modules:
        raise ValueError(f"No modules selected for split {split}")
    return modules


def render(module: Module, root: Path, output: Path, with_oracle: bool) -> None:
    solution = module.reference() if with_oracle else None
    shutil.copytree(TEMPLATE, output, ignore=shutil.ignore_patterns("__pycache__"))
    inputs = output / "environment/task"
    inputs.mkdir()
    for relative in [module.spec_id, *module.context]:
        target = inputs / Path(relative).name
        if target.exists():
            raise ValueError(
                f"Conflicting workspace names in {module.spec_id}: {target.name}"
            )
        shutil.copyfile(root / "benchmark/proof-from-scratch-module" / relative, target)
    # Harbor's packager only takes a short list of files at the task root.
    # Keep the upstream notices in a directory it publishes recursively.
    for filename in ("NOTICE", "LICENSE"):
        shutil.copyfile(root / filename, output / "environment" / filename)
    shutil.copytree(root / "LICENSES", output / "environment/LICENSES")
    if solution is None:
        shutil.rmtree(output / "solution")
    else:
        (output / "solution/solution.tla").write_bytes(solution.encode())
        if module.bundle and module.solution is None:
            changes = ""
            if module.helper_steps:
                changes = f"Adapted helper lines: {', '.join(module.helper_steps)}\n"
            label = "Adapted source" if changes else "Source"
            (output / "solution/NOTICE").write_text(
                f"TLAPS-Bench public proof for {module.spec_id}\n"
                f"{PROOFS_URL}/{module.bundle}.json\n"
                f"{changes}"
                f"{label} SHA-256: {hashlib.sha256(solution.encode()).hexdigest()}\n"
            )

    timeout = module.policy["effective_timeout_secs"]
    values = {
        "SLUG": module.slug,
        "TARGET": Path(module.spec_id).name,
        "SPEC_ID": module.spec_id,
        "SPLIT": module.split,
        "REVISION": REVISION,
        "BASE_TIMEOUT": str(module.policy["base_timeout_secs"]),
        "TIMEOUT": str(timeout),
        "VERIFIER_TIMEOUT": str(timeout + 60),
        "POLICY": json.dumps(module.policy, separators=(",", ":")),
        "UNIT_IDS": json.dumps(module.policy["proof_unit_ids"]),
        "ORACLE": str(solution is not None).lower(),
        "PROMPT": module.instruction,
    }
    for name in (
        "task.toml",
        "instruction.md",
        "environment/Dockerfile",
        "tests/test.sh",
        "solution/solve.sh",
    ):
        file = output / name
        if file.is_file():
            text = re.sub(r"@([A-Z_]+)@", lambda m: values[m[1]], file.read_text())
            file.write_text(text)
            if file.suffix == ".sh":
                file.chmod(0o755)

    # Harbor 0.23 uses tests/ as a separate Docker build context and skips
    # uploading the test scripts. Reuse all image layers except this final
    # COPY, without putting a grader or solution in the agent's build context.
    tests = output / "tests"
    shutil.copytree(inputs, tests / "task")
    shutil.copyfile(inputs.parent / "install-tools.sh", tests / "install-tools.sh")
    (tests / "Dockerfile").write_text(
        (inputs.parent / "Dockerfile").read_text()
        + "\nCOPY test.sh verify.py /tests/\n"
    )


class TLAPSBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        *,
        split: str | None = None,
        repo_path: Path | None = None,
        oracle_dir: Path | None = None,
        no_oracles: bool = False,
        require_oracles: bool = False,
        check_timeout: int = 600,
        list_only: bool = False,
    ):
        self.output_dir = output_dir
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split or ("all" if task_ids else "current")
        self.repo_path = repo_path
        self.oracle_dir = oracle_dir
        self.no_oracles = no_oracles
        self.require_oracles = require_oracles
        self.check_timeout = check_timeout
        self.list_only = list_only

    def _select(self, root: Path) -> list[Module]:
        options = {
            "split": self.split,
            "task_ids": self.task_ids,
            "limit": self.limit,
            "base_timeout": self.check_timeout,
            "no_oracles": self.no_oracles,
            "oracle_dir": str(self.oracle_dir) if self.oracle_dir else None,
        }
        export = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(PACKAGE / "_export.py"),
                str(root),
            ],
            input=json.dumps(options).encode(),
            capture_output=True,
        )
        if export.returncode:
            reason = export.stderr.decode(errors="replace").strip()
            raise ValueError(
                reason.splitlines()[-1] if reason else "Cannot load TLAPS-Bench"
            )
        return [Module(**d) for d in json.loads(export.stdout)]

    def _should_write(self, path: Path, module: Module) -> bool:
        if path.is_symlink():
            raise ValueError(f"Refusing to replace symlink: {path}")
        if not path.exists():
            return True
        if not self.overwrite:
            if self.require_oracles and not all(
                (path / "solution" / file).is_file()
                for file in ("solve.sh", "solution.tla")
            ):
                raise ValueError(
                    f"Existing task has no oracle, use --overwrite: {path}"
                )
            print(f"Skipping existing {path.name}")
            return False
        config = path / "task.toml"
        if not config.is_file() or config.is_symlink():
            raise ValueError(f"Refusing to replace non-task directory: {path}")
        task = tomllib.loads(config.read_text()).get("task", {})
        if task.get("name") != f"specular-org/{module.slug}":
            raise ValueError(f"Refusing to replace unrelated task: {path}")
        return True

    def _write(self, root: Path, modules: list[Module]) -> int:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        # Render the entire selection before replacing anything. In
        # particular, a failed proof download must leave prior tasks intact.
        pending = []
        with tempfile.TemporaryDirectory(dir=self.output_dir) as staging:
            for module in modules:
                path = self.output_dir / module.slug
                if not self._should_write(path, module):
                    continue
                render(module, root, Path(staging) / module.slug, not self.no_oracles)
                pending.append(path)
            for path in pending:
                if path.exists():
                    shutil.rmtree(path)
                (Path(staging) / path.name).rename(path)
        return len(pending)

    def run(self) -> None:
        if self.limit is not None and self.limit <= 0:
            raise ValueError("--limit must be positive")
        if self.check_timeout <= 0:
            raise ValueError("--check-timeout must be positive")
        if self.oracle_dir is not None and not self.oracle_dir.is_dir():
            raise ValueError(f"Not an oracle directory: {self.oracle_dir}")
        if self.no_oracles and (self.require_oracles or self.oracle_dir):
            raise ValueError(
                "--no-oracles conflicts with --oracle-dir and --require-oracles"
            )
        with tempfile.TemporaryDirectory() as tmp:
            root = snapshot(Path(tmp), self.repo_path)
            modules = self._select(root)
            missing = [m.spec_id for m in modules if not m.has_oracle]
            if missing and self.require_oracles:
                raise ValueError(f"No reference proof for: {', '.join(missing)}")
            if self.list_only:
                for module in modules:
                    print(
                        module.slug,
                        module.spec_id,
                        module.split,
                        module.policy["target_count"],
                        "oracle" if module.has_oracle else "-",
                        sep="\t",
                    )
                return

            written = self._write(root, modules)
        count = sum(m.policy["target_count"] for m in modules)
        oracles = 0 if self.no_oracles else len(modules) - len(missing)
        print(
            f"Selected {len(modules)} modules, {count} proof units, {oracles} references. "
            f"Wrote {written} tasks to {self.output_dir}"
        )
