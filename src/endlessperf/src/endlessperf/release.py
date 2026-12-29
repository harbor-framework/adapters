"""Read only the published EndlessPerf snapshot, including for local checkouts."""

import importlib.util
import json
import os
import subprocess
import tarfile
import tempfile
from contextlib import contextmanager
from pathlib import Path

UPSTREAM = "https://github.com/cogito233/EndlessPerf-Preview.git"
REVISION = "2ae6429f2c78a23a2211d3e39ff6b4441ecba71f"


@contextmanager
def release(source=None):
    """Export the pinned Git tree without untracked files or local modifications."""
    with tempfile.TemporaryDirectory(prefix="endlessperf-") as tmp:
        root = Path(tmp)
        if source is None:
            cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
            source = cache / "endlessperf" / REVISION
            if not (source / "HEAD").exists():
                subprocess.run(["git", "init", "-q", "--bare", source], check=True)
            git = ["git", "-C", source]
            if subprocess.run(
                [*git, "cat-file", "-e", REVISION], check=False
            ).returncode:
                subprocess.run(
                    [*git, "fetch", "--depth=1", UPSTREAM, REVISION], check=True
                )
        archive = root / "source.tar"
        subprocess.run(
            [
                "git",
                "-C",
                source,
                "archive",
                "-o",
                archive,
                REVISION,
                "tasks",
                "results",
                "harness",
                "fuzz",
                "scripts",
                "hidden_workloads.zip",
            ],
            check=True,
        )
        with tarfile.open(archive) as tree:
            tree.extractall(root, filter="data")
        subprocess.run(
            ["bash", "scripts/unpack_hidden.sh"],
            cwd=root,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        yield root


def harness(root):
    spec = importlib.util.spec_from_file_location("cpb", root / "harness/cpb.py")
    cpb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cpb)
    return cpb


def catalog(root):
    data = json.loads((root / "results/cells46.json").read_text())
    ids = data["tasks"]
    if len(ids) != 46 or set(ids) != {
        d.name for d in (root / "tasks").iterdir() if d.is_dir()
    }:
        raise ValueError("EndlessPerf task directories disagree with the 1.0 task list")
    return data


def reference(root, tid):
    fixed = root / "results/human_fixed_patches" / f"{tid}.human_fixed.patch"
    return fixed if fixed.is_file() else root / "tasks" / tid / "reference.patch"


def corpus(root, tid):
    directory = root / "fuzz/tasks" / tid
    metadata = json.loads((directory / "CORPUS.json").read_text())
    seeds = metadata["seeds"]
    if metadata["task"] != tid or metadata["status"] != "ok" or len(seeds) != 4:
        raise ValueError(f"Invalid frozen corpus for {tid}")
    digest = {}
    for seed in seeds:
        record = json.loads((directory / "base_digest" / f"{seed}.json").read_text())
        if record["seed"] != seed or record["task"] != tid or not record["digest"]:
            raise ValueError(f"Invalid base digest for {tid}, seed {seed}")
        digest[str(seed)] = record["digest"]
    return {
        "mode": "score",
        "version": metadata["version"],
        "seeds": seeds,
        "cases": metadata["cases"],
        "digest": digest,
    }
