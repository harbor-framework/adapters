"""Fetch one pinned video, verify it, and publish it atomically.

Used by the generator for its local cache and inside the image build. The
upstream downloader writes straight to the final path and later accepts any
file it finds there, so an interrupted download stays broken for good.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

ATTEMPTS = 4


class VideoError(RuntimeError):
    """The video could not be fetched or does not match its checksum."""


def matches(path: Path, sha256: str, size: int) -> bool:
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == sha256


def fetch(
    url: str, sha256: str, size: int, target: Path, *, backoff: float = 2.0
) -> Path:
    """Return ``target`` once it holds the expected bytes."""
    if matches(target, sha256, size):
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f".{target.name}.{os.getpid()}.partial")
    error = "no attempt made"
    try:
        for attempt in range(ATTEMPTS):
            if attempt:
                time.sleep(backoff * 2 ** (attempt - 1))
            try:
                with (
                    urllib.request.urlopen(url, timeout=60) as response,
                    partial.open("wb") as stream,
                ):
                    while chunk := response.read(1 << 20):
                        stream.write(chunk)
            except (OSError, http.client.HTTPException) as exc:
                error = f"{type(exc).__name__}: {exc}"
                continue
            if matches(partial, sha256, size):
                os.replace(partial, target)
                return target
            error = "size or checksum mismatch"
    finally:
        partial.unlink(missing_ok=True)
    raise VideoError(f"cannot fetch {url}: {error}")


if __name__ == "__main__":
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    fetch(spec["url"], spec["sha256"], spec["size"], Path(sys.argv[2]))
