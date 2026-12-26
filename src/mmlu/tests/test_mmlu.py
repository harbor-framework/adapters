import csv
import errno
import os
import socket
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from runpy import run_path

from mmlu.adapter import TEMPLATE, build, dataset_digest, read_source

grader = run_path(TEMPLATE / "tests" / "grade.py")
read_submission, score = grader["read_submission"], grader["score"]


class TestMMLU(unittest.TestCase):
    def test_csv_task_preserves_choices_and_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source copy"
            source.mkdir()
            with (source / "sample_subject_test.csv").open("w", newline="") as f:
                csv.writer(f).writerows([
                    ["Context, with a comma\nand a new line", "one", "two", "three", "four", "C"],
                    ["Second question", "a", "b", "c", "d", "A"],
                ])
            name = "mmlu-test-sample-subject-00001"
            first = build(source, root / "first", task_ids=[name])
            second = build(source, root / "second", limit=1)
            self.assertEqual(first, second)
            self.assertTrue(first["source"]["revision"].startswith("local-"))
            self.assertEqual(first, build(source, root / "first", limit=1, overwrite=True))
            task = root / "first" / name
            self.assertIn("Context, with a comma\nand a new line\n\nA. one\nB. two\nC. three\nD. four",
                          (task / "instruction.md").read_text())
            self.assertEqual((task / "tests/gold.txt").read_bytes(), b"C\n")
            self.assertNotIn("gold", (task / "environment/Dockerfile").read_text())
            self.assertEqual(first["tasks"][0]["registry_name"], f"mmlu/{name}")
            self.assertTrue(first["tasks"][0]["task_digest"].startswith("sha256:"))
            self.assertIn(first["tasks"][0]["task_digest"], (task.parent / "dataset.toml").read_text())

    def test_reordered_rows_change_source_fingerprint(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp)
            csv_file = source / "sample_subject_test.csv"
            original = "First,a,b,c,d,A\nSecond,a,b,c,d,D\n"
            csv_file.write_text(original)
            _, first = read_source(source)
            csv_file.write_text("".join(reversed(original.splitlines(keepends=True))))
            _, reordered = read_source(source)
            self.assertEqual(first[0].name, reordered[0].name)
            self.assertNotEqual(dataset_digest(first), dataset_digest(reordered))

    def test_verifier_contract(self):
        for answer, expected in [(b"C", 1), (b"C\n", 1), (b"C\r\n", 1), (b"A", 0), (b"", 0),
                                 (b" A", 0), (b"c\n", 0), (b"A C", 0), (b"C\n\n", 0),
                                 (b" \tC \r\n", 0), (b"C ", 0), (b"C\r", 0), (b"C" + b" " * 32, 0), (b"C D", 0)]:
            with self.subTest(answer=answer):
                self.assertEqual(score(answer, b"C"), expected)
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "target"
            link = Path(temp) / "answer"
            target.write_text("C")
            link.symlink_to(target)
            self.assertIsNone(read_submission(link))
            self.assertIsNone(read_submission(Path(temp)))
            self.assertEqual(read_submission(target), b"C")

    def test_invalid_submission_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "answer"
            path.touch()
            self.assertIsNone(read_submission(path / "child"))
            path.unlink()
            with socket.socket(socket.AF_UNIX) as sock:
                sock.bind(str(path))
                self.assertIsNone(read_submission(path))
        with patch.object(os, "open", side_effect=OSError(errno.EIO, "I/O error")):
            with self.assertRaises(OSError):
                read_submission(path)
