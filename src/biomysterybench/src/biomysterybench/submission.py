"""Bounded, no-follow reads shared by the verifier and transcript audit."""

import os
import stat
from pathlib import Path

MAX_BYTES = 1_000_000


def _read(directory: int, name: str) -> str:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(name, flags, dir_fd=directory)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError(f"Invalid artifact: {name}")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError(f"Oversized artifact: {name}")
        return data.decode("utf-8")
    finally:
        os.close(fd)


def read_submission(workspace: Path) -> tuple[str, str]:
    directory = os.open(workspace, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        try:
            answer = _read(directory, "answer.txt")
        except FileNotFoundError:
            answer = ""
        try:
            report = _read(directory, "report.md")
        except (OSError, ValueError):
            # The rubric grades the answer. Unusable optional evidence is omitted.
            report = ""
        return answer, report
    finally:
        os.close(directory)
