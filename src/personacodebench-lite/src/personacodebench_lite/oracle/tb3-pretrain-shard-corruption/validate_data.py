"""
Read-only check of the training chunks.

Every chunk listed in index.json must exist, have a positive chunk_size and match
its SHA-256 in integrity.json. Run before training:
    python validate_data.py [--quiet]
"""
import argparse
import hashlib
import json
import os
import re
import sys

DATA_DIR = "/app/data/train"


class IntegrityError(Exception):
    """The data does not match its index or manifest."""


def _load(data_dir, name):
    try:
        with open(os.path.join(data_dir, name), encoding="utf-8") as f:
            value = json.load(f)
    except (OSError, ValueError) as error:
        raise IntegrityError(f"{name}: {error}") from error
    if not isinstance(value, dict):
        raise IntegrityError(f"{name}: expected a JSON object")
    return value


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def check_integrity(data_dir: str) -> int:
    """Return the number of verified chunks, or raise IntegrityError."""
    chunks = _load(data_dir, "index.json").get("chunks")
    if not isinstance(chunks, list) or not chunks:
        raise IntegrityError("index.json: the chunk list is missing or empty")
    names = []
    for position, chunk in enumerate(chunks):
        name = chunk.get("filename") if isinstance(chunk, dict) else None
        if not isinstance(name, str) or not name:
            raise IntegrityError(f"index.json: chunk {position} has no filename")
        if name in names:
            raise IntegrityError(f"index.json: duplicate filename {name}")
        size = chunk.get("chunk_size")
        if type(size) is not int or size <= 0:
            raise IntegrityError(f"{name}: chunk_size must be a positive integer")
        names.append(name)

    manifest = _load(data_dir, "integrity.json")
    if type(manifest.get("version")) is not int or manifest["version"] != 1:
        raise IntegrityError("integrity.json: unsupported version")
    digests = manifest.get("chunks")
    if not isinstance(digests, dict):
        raise IntegrityError("integrity.json: chunks must be an object")
    if set(digests) != set(names):
        different = ", ".join(sorted(set(digests) ^ set(names)))
        raise IntegrityError(f"integrity.json: filenames differ from index.json: {different}")
    for name in names:
        expected = digests[name]
        if not isinstance(expected, str) or not re.fullmatch("[0-9a-f]{64}", expected):
            raise IntegrityError(f"integrity.json: malformed SHA-256 for {name}")
        try:
            actual = _sha256(os.path.join(data_dir, name))
        except OSError as error:
            raise IntegrityError(f"{name}: {error}") from error
        if actual != expected:
            raise IntegrityError(f"{name}: checksum mismatch")
    return len(names)


def validate(data_dir: str, quiet: bool = False) -> bool:
    try:
        count = check_integrity(data_dir)
    except IntegrityError as error:
        print("ERROR: " + " ".join(str(error).split()), file=sys.stderr)
        return False
    if not quiet:
        print(f"Checking {count} chunks...")
        print(f"Validation OK: all {count} chunks present and non-empty.")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify the training chunks.")
    parser.add_argument("--quiet", action="store_true", help="print nothing on success")
    sys.exit(0 if validate(DATA_DIR, parser.parse_args().quiet) else 1)
