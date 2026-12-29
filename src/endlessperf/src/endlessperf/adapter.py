"""Generate Harbor task directories without placing held-out data in build contexts."""

import re
import shutil
import tempfile
import tomllib
from pathlib import Path

from .release import REVISION, catalog, harness, reference, release

TEMPLATE = Path(__file__).with_name("task-template")


class EndlessPerfAdapter:
    def __init__(
        self, output_dir, source=None, task_ids=None, limit=None, overwrite=False
    ):
        self.output_dir = Path(output_dir)
        self.source = source
        self.task_ids = task_ids
        self.limit = limit
        self.overwrite = overwrite

    def run(self):
        with release(self.source) as root:
            cpb = harness(root)
            ids = catalog(root)["tasks"]
            if self.task_ids:
                unknown = set(self.task_ids) - set(ids)
                if unknown:
                    raise ValueError(f"Unknown task IDs: {sorted(unknown)}")
                ids = [tid for tid in ids if tid in self.task_ids]
            self.output_dir.mkdir(parents=True, exist_ok=True)
            for tid in ids[: self.limit]:
                dest = self.output_dir / tid
                if dest.exists():
                    if not self.overwrite:
                        raise FileExistsError(
                            f"{dest} exists. Use --overwrite to regenerate."
                        )
                    config = tomllib.loads((dest / "task.toml").read_text())
                    if (
                        config["task"]["name"] != f"endlessperf/{tid}"
                        or dest.is_symlink()
                    ):
                        raise ValueError(f"Unrelated output path: {dest}")
                with tempfile.TemporaryDirectory(dir=self.output_dir) as tmp:
                    staged = Path(tmp) / tid
                    self.generate(root, cpb, tid, staged)
                    if dest.exists():
                        dest.rename(Path(tmp) / "old")
                    staged.rename(dest)
                print(dest)

    @staticmethod
    def generate(root, cpb, tid, dest):
        src = root / "tasks" / tid
        task, errors, _ = cpb.check_task(str(src))
        if errors:
            raise ValueError(f"{tid}: {errors}")
        dockerfile = (src / "Dockerfile").read_text().rstrip()
        workdir = re.findall(r"^WORKDIR (\S+)", dockerfile, re.MULTILINE)[-1]
        repo = task.get("repo_dir") or ("/work/repo" if workdir == "/work" else workdir)
        scripts = re.search(r"^COPY .*test[.]sh .*?(/\w+)/$", dockerfile, re.MULTILINE)[
            1
        ]
        statement = (src / "problem.md").read_text()
        link = ""
        if "bash workloads/visible/" in statement:
            link = (
                f"RUN ln -s {scripts}/workloads workloads && "
                "echo /workloads >> .git/info/exclude"
            )
        values = {
            "tid": tid,
            "statement": statement,
            "revision": REVISION,
            "track": task["track"],
            "language": task["language"],
            "repo": repo,
            "scripts": scripts,
            "workdir": workdir,
            "dockerfile": dockerfile,
            "commit": task["base_commit"],
            "link": link,
        }
        for path in TEMPLATE.rglob("*"):
            if path.is_file():
                target = dest / path.relative_to(TEMPLATE)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(path.read_text().format(**values))
                if target.suffix == ".sh":
                    target.chmod(0o755)
        shutil.copyfile(reference(root, tid), dest / "solution/reference.patch")
        for path in src.rglob("*"):
            rel = path.relative_to(src)
            if (
                path.is_file()
                # The original image mounts workloads at runtime. Our filtered
                # context copies visible inputs, which upstream ignores.
                and rel.name != "Dockerfile"
                and rel.as_posix() != ".dockerignore"
                and not cpb._agent_private(rel.as_posix())
            ):
                target = dest / "environment" / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
