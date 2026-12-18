"""Read agent review artifacts identically in both evaluation paths."""

import json
import os
import stat
from pathlib import Path


def load_submission(path: Path) -> list[str]:
    # Reject devices, FIFOs and links before opening; never follow agent paths.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > 1_000_000:
            raise ValueError("Invalid submission file")
        payload = stream.read(1_000_001)
    if len(payload) > 1_000_000:
        raise ValueError("Oversized submission")
    values = json.loads(payload)
    if not isinstance(values, list) or len(values) > 500:
        raise ValueError("Expected at most 500 review candidates")
    if any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError("Candidates must be nonempty strings")
    return values
