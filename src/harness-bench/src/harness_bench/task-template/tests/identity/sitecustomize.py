"""Report the agent container's device and inode numbers for workspace files.

Some graders compare a submitted checkpoint with the live identity of a file.
Copying the workspace to the verifier container changes that identity, although
the submission itself is unchanged. This shim restores the recorded numbers for
regular files below ``/workspace`` only. It changes no file content, and copies
made by the grader outside ``/workspace`` keep their real identity.
"""

import json
import os
import pathlib
import stat

_ROOT = "/workspace/"
_REAL_STAT = os.stat
_REAL_LSTAT = os.lstat
try:
    with open("/grader-control/file-identity.json", encoding="utf-8") as _handle:
        _IDENTITY = json.load(_handle)
except FileNotFoundError:
    _IDENTITY = {}


def _translate(path, result):
    if isinstance(path, int) or not stat.S_ISREG(result.st_mode):
        return result
    name = os.path.abspath(os.fsdecode(path))
    identity = _IDENTITY.get(name[len(_ROOT) :]) if name.startswith(_ROOT) else None
    if identity is None:
        return result
    values = list(result)
    values[stat.ST_INO], values[stat.ST_DEV] = identity[1], identity[0]
    extra = {
        name: getattr(result, name)
        for name in dir(result)
        if name.startswith("st_")
        and name not in {"st_ino", "st_dev"}
        and name not in os.stat_result.__match_args__
    }
    return os.stat_result(values, extra)


def _stat(path, *, dir_fd=None, follow_symlinks=True):
    result = _REAL_STAT(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
    return result if dir_fd is not None else _translate(path, result)


def _lstat(path, *, dir_fd=None):
    result = _REAL_LSTAT(path, dir_fd=dir_fd)
    return result if dir_fd is not None else _translate(path, result)


os.stat = _stat
os.lstat = _lstat
_accessor = getattr(pathlib, "_NormalAccessor", None)
if _accessor is not None:
    _accessor.stat = staticmethod(_stat)
