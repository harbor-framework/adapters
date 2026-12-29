import subprocess
import tempfile
import unittest
from pathlib import Path

from endlessperf.verifier import patch_command


class PatchExportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.git("init", "-q")
        (self.repo / "adler32.c").write_text("int value = 0;\n")
        self.git("add", "adler32.c")
        self.git(
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@local",
            "commit",
            "-qm",
            "base",
        )

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo)

    def export(self, tid):
        command = patch_command({"id": tid, "base_commit": "HEAD"})
        return subprocess.check_output(["sh", "-c", command], cwd=self.repo)

    def test_zlib_patch_unchanged_after_build(self):
        (self.repo / "adler32.c").write_text("int value = 1;\n")
        (self.repo / "new.c").write_text("int helper;\n")
        before = self.export("c-t3-zlib-001")
        self.assertIn(b"+int value = 1;", before)
        self.assertIn(b"+int helper;", before)

        (self.repo / ".cpb_configured").touch()
        self.assertEqual(self.export("c-t3-zlib-001"), before)
        self.git("add", ".cpb_configured")
        self.assertEqual(self.export("c-t3-zlib-001"), before)

    def test_exclusion_is_specific_to_zlib_root(self):
        (self.repo / ".cpb_configured").touch()
        (self.repo / "subdir").mkdir()
        (self.repo / "subdir/.cpb_configured").touch()
        self.assertIn(b"b/subdir/.cpb_configured", self.export("c-t3-zlib-001"))
        self.assertIn(b"b/.cpb_configured", self.export("c-t1-cjson-001"))
