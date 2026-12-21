"""Bound reads of files supplied by the agent."""

import os
import stat
from pathlib import Path

MAX_BYTES = 1_000_000


def read_submission(path: Path) -> str:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                return ""
            with os.fdopen(fd, "rb", closefd=False) as file:
                data = file.read(MAX_BYTES + 1)
            return data.decode("utf-8") if len(data) <= MAX_BYTES else ""
        finally:
            os.close(fd)
    except (OSError, UnicodeError):
        return ""
