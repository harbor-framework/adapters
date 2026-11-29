"""Add executable reference solutions to three native DevRev v1 tasks."""

import hashlib
import shutil
import tempfile
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
DIGESTS = {
    "eng-l1-b": "51ba3d83ba39b3ccaa918bce7480f8f9b2734c06290cafb611fd0f2c706b973f",
    "sales-l1-a": "62786ec91532c5b1f85dd0e35b0d3124301b4559f09b440bcf80178598f74e0b",
    "support-l1-a": "7d7f2541f385cebb652747506d9a16d08827707c9efc17bd294990428943f4d8",
}
# These seven files constitute each published v1 task. The order and encoding
# match Harbor Packager.compute_content_hash on the original release.
FILES = (
    "README.md", "environment/Dockerfile", "instruction.md", "task.toml",
    "tests/criteria.yaml", "tests/test.sh", "tests/trajectory.json",
)


def task_digest(task):
    outer = hashlib.sha256()
    for name in FILES:
        content_hash = hashlib.sha256((task / name).read_bytes()).hexdigest()
        outer.update(f"{name}\0{content_hash}\n".encode())
    return outer.hexdigest()


class EnterpriseBenchAdapter:
    def __init__(self, source_dir, output_dir, limit=None, overwrite=False, task_ids=None):
        self.source_dir = Path(source_dir).resolve()
        self.output_dir = Path(output_dir).resolve()
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids

    def run(self):
        ids = list(DIGESTS) if self.task_ids is None else self.task_ids
        if len(set(ids)) != len(ids) or set(ids) - DIGESTS.keys():
            raise ValueError(f"Select unique task IDs from {', '.join(DIGESTS)}")
        if self.limit is not None and self.limit < 1:
            raise ValueError("--limit must be positive")
        ids = ids[:self.limit]
        if self.source_dir == self.output_dir or self.output_dir.is_relative_to(self.source_dir):
            raise ValueError("Choose an output directory outside the original release")
        for task_id in ids:
            if task_digest(self.source_dir / task_id) != DIGESTS[task_id]:
                raise ValueError(f"{task_id} differs from the published DevRev v1 task")
            dest = self.output_dir / task_id
            if dest.is_symlink() or (dest.exists() and not dest.is_dir()):
                raise ValueError(f"Unexpected output path: {dest}")
            if dest.exists():
                if not self.overwrite:
                    raise FileExistsError(f"{dest} already exists. Use --overwrite to regenerate.")
                # Replace only files this adapter owns. Preserve unrelated user files.
                managed = {*FILES, "solution/solve.sh", "solution/solve.py", "solution/crm.py"}
                for item in dest.rglob("*"):
                    if item.is_symlink() or (item.is_file() and item.relative_to(dest).as_posix() not in managed):
                        raise ValueError(f"Refusing to replace unmanaged output: {item}")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for task_id in ids:
            dest = self.output_dir / task_id
            with tempfile.TemporaryDirectory(dir=self.output_dir, prefix=".enterprisebench-") as temp:
                staging = Path(temp) / "new"
                for name in FILES:
                    target = staging / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(self.source_dir / task_id / name, target)
                sol = staging / "solution"
                sol.mkdir()
                shutil.copy2(PACKAGE / "oracles" / "crm.py", sol / "crm.py")
                shutil.copy2(PACKAGE / "oracles" / (task_id.replace("-", "_") + ".py"), sol / "solve.py")
                (sol / "solve.sh").write_bytes((PACKAGE / "task-template/solution/solve.sh")
                                               .read_bytes().replace(b"\r\n", b"\n"))
                (sol / "solve.sh").chmod(0o755)
                (staging / "tests/test.sh").chmod(0o755)
                backup = Path(temp) / "old"
                if dest.exists():
                    dest.rename(backup)
                try:
                    staging.rename(dest)
                except OSError:
                    if backup.exists():
                        backup.rename(dest)
                    raise
        return ids
