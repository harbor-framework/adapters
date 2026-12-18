"""Rebuild the Harbor judge's task and /tmp inputs offline. Never run submitted code."""

import argparse
import os
import runpy
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from .adapter import MODEL_REVISIONS, MODELS, TEMPLATE_DIR

HANDOFF = TEMPLATE_DIR / "environment/handoff.py"


def restore_model_files(helper: dict, manifest: dict, extractor, stage: Path, hub: Path | None) -> None:
    """Only files deduplicated inside the judge's two mounts need a local model cache."""
    model = manifest["model"] or {}
    entries = [e for e in model.get("files", []) if e["path"].startswith(("home/task/", "tmp/"))]
    if not entries:
        return
    if hub is None:
        raise ValueError("Task or /tmp contains omitted model files. Supply --hub with the pinned Hub cache")
    needed = {entry["blob"] for entry in entries}
    blobs = [blob for blob in model["left_out"] if blob["name"] in needed]
    # place_model_files verifies the Hub hashes and moves blobs. Never move or chmod live cache files.
    relative = Path(model["repository"]).relative_to(helper["HUB"]) / "blobs"
    (stage / relative).mkdir(parents=True)
    for blob in blobs:
        name = relative / blob["name"]
        shutil.copyfile(hub / name, stage / name)
    helper["place_model_files"]({"model": {**model, "files": entries, "left_out": blobs}}, extractor, stage)


def restore(trial: Path, hub: Path | None = None) -> Path:
    handoff = trial / "artifacts/var/lib/ib_handoff"
    target = trial / "rejudge"
    if os.path.lexists(target):
        raise FileExistsError(f"Archive the previous attempt first: {target}")
    # Use the installed verifier's checks and safe extractor, never scripts in the submission.
    helper = runpy.run_path(str(HANDOFF))
    model = MODELS["mistral-7b"]
    helper["verify"](argparse.Namespace(handoff=handoff, model=model, revision=MODEL_REVISIONS[model]))
    with (handoff / "manifest.json").open("rb") as stream:
        manifest = helper["read_manifest"](stream)
    with TemporaryDirectory(dir=trial) as scratch:
        root = Path(scratch)
        home, output = root / "home", root / "output"
        home.mkdir()
        tmp = output / "tmp"
        tmp.mkdir(parents=True)
        extractor = helper["Extractor"]({"home": home, "tmp": tmp})
        command = [sys.executable, "-I", str(HANDOFF), "stream", str(handoff)]
        with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
            extractor.extract(process.stdout)
            # The tar reader may finish before the stream's final padding and digest check.
            while process.stdout.read(1 << 20):
                pass
            if process.wait() or extractor.counts["refused"]:
                raise ValueError("Hand-off changed or contains unsafe entries")
        task = home / "task"
        if task.is_symlink() or not task.is_dir():
            raise ValueError("Expected a real task directory")
        restore_model_files(helper, manifest, extractor, root / "staging", hub)
        extractor.finish()
        task.rename(output / "task")
        output.chmod(0o700)
        output.rename(target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument(
        "--hub", type=Path, help="Local Hugging Face hub directory, only for omitted task or /tmp blobs"
    )
    args = parser.parse_args()
    try:
        print(restore(args.trial, args.hub))
    except (OSError, ValueError, tarfile.TarError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
