"""Locate, verify and serialize the upstream PersonaCodeBench Lite dataset."""

from __future__ import annotations

import base64
import hashlib
import logging
import shutil
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

UPSTREAM_REPO = "https://github.com/MatrAIx-ai/PersonaCodeBench"
UPSTREAM_COMMIT = "5e86b0f2fec553573c68ed4a9dfa46e664f2a7e1"
PARQUET_NAME = "personacodebench-lite.parquet"
PARQUET_SHA256 = "1fbfa744b505609e02d83f9a7d7bacb41b3f72777185f131bcdc7aeb10c460ed"
# The Parquet file is stored in Git LFS. This URL serves its contents over HTTPS.
PARQUET_URL = (
    "https://media.githubusercontent.com/media/MatrAIx-ai/PersonaCodeBench/"
    f"{UPSTREAM_COMMIT}/{PARQUET_NAME}"
)
_CACHE = Path.home() / ".cache" / "personacodebench-lite" / UPSTREAM_COMMIT


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_parquet(source: Path | None) -> Path:
    """Return a verified dataset file, downloading the pinned one if needed."""
    if source is not None:
        path = source / PARQUET_NAME if source.is_dir() else source
        if not path.is_file():
            raise FileNotFoundError(f"no {PARQUET_NAME} at {source}")
    else:
        path = _CACHE / PARQUET_NAME
        if not path.is_file():
            logger.info("downloading %s", PARQUET_URL)
            path.parent.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(".partial")
            with (
                urllib.request.urlopen(PARQUET_URL, timeout=300) as response,
                partial.open("wb") as handle,
            ):
                shutil.copyfileobj(response, handle)
            partial.replace(path)
    actual = _sha256(path)
    if actual != PARQUET_SHA256:
        raise ValueError(
            f"{path} has sha256 {actual}, expected {PARQUET_SHA256}. "
            "A 134-byte file is a Git LFS pointer: run `git lfs pull`."
        )
    return path


def encode_row(row: dict) -> dict:
    """Make a dataset row JSON-safe. ``decode_row`` restores it exactly."""
    assets = [
        {
            **asset,
            "inline_bytes": None
            if asset["inline_bytes"] is None
            else base64.b64encode(asset["inline_bytes"]).decode("ascii"),
        }
        for asset in row["assets"]
    ]
    return {**row, "assets": assets}


def decode_row(value: dict) -> dict:
    assets = [
        {
            **asset,
            "inline_bytes": None
            if asset["inline_bytes"] is None
            else base64.b64decode(asset["inline_bytes"]),
        }
        for asset in value["assets"]
    ]
    return {**value, "assets": assets}
