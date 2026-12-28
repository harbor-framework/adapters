"""Regressions for untrusted submissions and interrupted verifier publication."""

import errno
import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from supergpqa.adapter import SuperGPQAAdapter


@pytest.fixture
def grading(tmp_path, monkeypatch):
    row = {
        "uuid": "0" * 32,
        "question": "Choose.",
        "options": ["wrong", "correct"],
        "answer": "correct",
        "answer_letter": "B",
        "discipline": "Science",
        "field": "Physics",
        "subfield": "Mechanics",
        "difficulty": "easy",
        "is_calculation": False,
    }
    task = SuperGPQAAdapter(tmp_path / "tasks", [row]).run()[0]
    monkeypatch.syspath_prepend(str(task / "tests"))
    spec = importlib.util.spec_from_file_location(
        "boundary_grader", task / "tests/grade.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    answer, output = tmp_path / "answer.txt", tmp_path / "output"
    output.mkdir()
    command = [
        sys.executable,
        str(task / "tests/grade.py"),
        "--answer",
        str(answer),
        "--record",
        str(task / "tests/record.json"),
        "--output-dir",
        str(output),
    ]
    return module, answer, output, task, command


@pytest.mark.parametrize(
    "case,status",
    [
        ("missing", "missing_answer"),
        ("directory", "invalid_answer_type"),
        ("fifo", "invalid_answer_type"),
        ("symlink", "invalid_answer_type"),
        ("broken-symlink", "invalid_answer_type"),
        ("invalid-utf8", "invalid_answer_encoding"),
        ("oversize", "answer_too_large"),
    ],
)
def test_invalid_submission_produces_zero_without_hanging(grading, case, status):
    _, answer, output, _, command = grading
    (output / "reward.txt").write_text("1\n")
    (output / "result.json").write_text('{"stale": true}')
    if case == "directory":
        answer.mkdir()
    elif case == "fifo":
        os.mkfifo(answer)
    elif case in ("symlink", "broken-symlink"):
        target = answer.with_name("target")
        if case == "symlink":
            target.write_text("Answer: B")
        answer.symlink_to(target)
    elif case == "invalid-utf8":
        answer.write_bytes(b"\xff")
    elif case == "oversize":
        answer.write_bytes(b"x" * 33)
    result = subprocess.run(
        command + ["--max-answer-bytes", "32"],
        capture_output=True,
        timeout=5,
        check=False,
    )
    assert result.returncode == 1, result.stderr
    assert (output / "reward.txt").read_text() == "0\n"
    assert json.loads((output / "result.json").read_text())["status"] == status
    assert not list(output.glob(".*.tmp"))


def test_exact_size_limit_is_scored_without_truncation(grading):
    _, answer, output, _, command = grading
    answer.write_bytes(b"Answer: B" + b" " * (32 - len(b"Answer: B")))
    result = subprocess.run(
        command + ["--max-answer-bytes", "32"],
        capture_output=True,
        timeout=5,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (output / "reward.txt").read_text() == "1\n"


def test_growth_after_stat_remains_bounded(grading, monkeypatch):
    module, answer, _, _, _ = grading
    answer.write_bytes(b"x" * 33)
    monkeypatch.setattr(
        module.os, "fstat", lambda _: SimpleNamespace(st_mode=stat.S_IFREG, st_size=0)
    )
    assert module.read_answer(answer, 32) == (None, "answer_too_large")


def test_path_replacement_after_open_does_not_retarget_descriptor(grading, monkeypatch):
    module, answer, _, _, _ = grading
    answer.write_text("Answer: B")
    replacement = answer.with_name("replacement")
    replacement.write_text("Answer: A")
    original = module.os.open

    def swap(path, flags):
        descriptor = original(path, flags)
        answer.unlink()
        answer.symlink_to(replacement)
        return descriptor

    monkeypatch.setattr(module.os, "open", swap)
    assert module.read_answer(answer, 32) == ("Answer: B", "scored")


def test_submission_permission_failure_is_invalid(grading, monkeypatch):
    module, answer, _, _, _ = grading

    def denied(*args, **kwargs):
        raise PermissionError(errno.EACCES, "denied")

    monkeypatch.setattr(module.os, "open", denied)
    assert module.read_answer(answer, 32) == (None, "unreadable_answer")


def test_real_io_failure_is_not_a_zero_reward(grading, monkeypatch):
    module, answer, _, _, _ = grading

    def failed(*args, **kwargs):
        raise OSError(errno.EIO, "I/O failure")

    monkeypatch.setattr(module.os, "open", failed)
    with pytest.raises(OSError, match="I/O failure"):
        module.read_answer(answer, 32)


@pytest.mark.parametrize("failure", ["gold", "scorer", "reward-publication"])
def test_verifier_failures_do_not_leave_stale_completion(grading, monkeypatch, failure):
    module, answer, output, task, command = grading
    answer.write_text("Answer: B")
    (output / "result.json").write_text('{"stale": true}')
    (output / "reward.txt").write_text("1\n")
    monkeypatch.setattr(sys, "argv", command[1:])
    if failure == "gold":
        (task / "tests/record.json").write_text("invalid json")
    elif failure == "scorer":

        def fail(*args):
            raise RuntimeError("scorer failure")

        monkeypatch.setattr(module, "score_response", fail)
    else:
        write = module.atomic_write

        def fail(path, text):
            if path.name == "reward.txt":
                raise OSError(errno.EIO, "publish failure")
            write(path, text)

        monkeypatch.setattr(module, "atomic_write", fail)
    with pytest.raises((ValueError, RuntimeError, OSError)):
        module.main()
    assert not (output / "reward.txt").exists()
    if failure != "reward-publication":
        assert not (output / "result.json").exists()
    else:
        assert json.loads((output / "result.json").read_text())["reward"] == 1


def test_failed_atomic_replace_preserves_old_file_and_cleans_temporary(
    grading, monkeypatch
):
    module, _, output, _, _ = grading
    target = output / "result.json"
    target.write_text('{"old": 1}')

    def fail(source, destination):
        assert json.loads(Path(source).read_text()) == {"new": 2}
        assert json.loads(Path(destination).read_text()) == {"old": 1}
        raise OSError(errno.EIO, "replace failure")

    monkeypatch.setattr(module.os, "replace", fail)
    with pytest.raises(OSError, match="replace failure"):
        module.atomic_write(target, '{"new": 2}')
    assert json.loads(target.read_text()) == {"old": 1}
    assert not list(output.glob(".*.tmp"))
