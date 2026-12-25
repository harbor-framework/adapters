"""Materialize pinned public tensor inputs, rejecting truncated or changed bytes."""

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_CACHE = Path("/opt/flashinfer-tensors")
DOWNLOAD_ATTEMPTS = 3
RETRY_BACKOFF_SEC = 1.0


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _verify_file(path: Path, expected_size: int, expected_sha256: str) -> None:
    if path.stat().st_size != expected_size or digest(path) != expected_sha256:
        raise ValueError(f"Tensor checksum mismatch: {path}")


def _download_atomic(url: str, cached: Path, spec: dict) -> None:
    headers = {}
    token = os.environ.get("HF_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    tmp = cached.with_name(f".{spec['sha256']}.{os.getpid()}.tmp")
    last_error: Exception | None = None
    for attempt in range(DOWNLOAD_ATTEMPTS):
        try:
            req = urllib.request.Request(url, headers=headers)
            with (
                urllib.request.urlopen(req, timeout=120) as stream,
                tmp.open("wb") as out,
            ):
                while chunk := stream.read(1024 * 1024):
                    out.write(chunk)
            _verify_file(tmp, spec["size"], spec["sha256"])
            os.replace(tmp, cached)
            return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            tmp.unlink(missing_ok=True)
            last_error = exc
            if attempt + 1 < DOWNLOAD_ATTEMPTS:
                time.sleep(RETRY_BACKOFF_SEC * (2**attempt))
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
    assert last_error is not None
    raise last_error


def _link_target(cached: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() and Path(os.readlink(target)) == cached:
        return
    tmp_link = target.with_name(f".{target.name}.{os.getpid()}.link")
    tmp_link.unlink(missing_ok=True)
    try:
        os.symlink(cached, tmp_link)
        os.replace(tmp_link, target)
    except Exception:
        tmp_link.unlink(missing_ok=True)
        raise


def prepare(root: Path, manifest: dict, cache: Path = DEFAULT_CACHE) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    for relative, spec in manifest["blobs"].items():
        target = root / relative
        cached = cache / spec["sha256"]
        if not cached.exists():
            url = (
                "https://huggingface.co/datasets/flashinfer-ai/flashinfer-trace/resolve/"
                + manifest["dataset_revision"]
                + "/"
                + relative
            )
            _download_atomic(url, cached, spec)
        else:
            _verify_file(cached, spec["size"], spec["sha256"])
        _link_target(cached, target)


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("manifest", type=Path)
    p.add_argument("cache", type=Path, nargs="?", default=DEFAULT_CACHE)
    a = p.parse_args()
    prepare(a.root, json.loads(a.manifest.read_text()), a.cache)


def check_gpu(target: str) -> None:
    """Do not collect timing results under a different prompt/hardware target."""
    import torch

    if torch.cuda.device_count() != 1:
        raise RuntimeError("Exactly one visible CUDA GPU is required")
    actual = torch.cuda.get_device_name(0)
    if target.lower().replace(" ", "") not in actual.lower().replace(" ", ""):
        raise RuntimeError(f"Requested GPU {target!r}, found {actual!r}")
