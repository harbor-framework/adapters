"""Derive a deterministic runtime archive from the verified upstream git archive."""
import gzip
import hashlib
import io
import tarfile
from pathlib import PurePosixPath

ORIGINAL = "1fb2a2fd958b0c4f00f3deefc0370a6111570e4366a6ca20302a3f979f36a230"
SORTED = "286b1c6955f9cc55946dcf023dde96136a937512bc2503741af37eacf2a47c27"


def runtime_archive(data):
    output = io.BytesIO()
    included = {"minihack", "setup.py", "version.txt", "MANIFEST.in", "LICENSE", "README.md", "pyproject.toml"}
    patched = False
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as src, \
            gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as gz, \
            tarfile.open(fileobj=gz, mode="w") as dst:
        for entry in sorted(src, key=lambda item: item.name):
            path = PurePosixPath(entry.name)
            if path.parts[0] not in included or entry.isdir():
                continue
            if not entry.isfile() or ".." in path.parts:
                raise ValueError("Unsafe MiniHack member")
            content = src.extractfile(entry).read()
            if entry.name == "minihack/envs/boxohack.py":
                if patched or hashlib.sha256(content).hexdigest() != ORIGINAL:
                    raise ValueError("Unexpected upstream Boxoban loader")
                content = content.replace(b"os.listdir(cur_levels_path)", b"sorted(os.listdir(cur_levels_path))")
                if hashlib.sha256(content).hexdigest() != SORTED:
                    raise ValueError("Boxoban patch mismatch")
                patched = True
            item = tarfile.TarInfo(entry.name)
            item.size, item.mode = len(content), entry.mode
            dst.addfile(item, io.BytesIO(content))
    if not patched:
        raise ValueError("Missing Boxoban loader")
    return output.getvalue()
