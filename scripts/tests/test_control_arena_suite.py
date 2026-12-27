import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import generate_control_arena as suite


class ControlArenaSuiteTests(unittest.TestCase):
    def test_registered_packages_have_locked_entry_points(self):
        import tomllib

        for package in set(suite.ADAPTERS.values()):
            project = suite.PACKAGES / package
            config = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))
            self.assertIn(package, config["project"]["scripts"])
            self.assertTrue((project / "uv.lock").is_file())
            if config["build-system"]["build-backend"] == "uv_build":
                default = config["project"]["name"].replace("-", "_")
                module = config.get("tool", {}).get("uv", {}).get("build-backend", {}).get("module-name", default)
                self.assertTrue((project / "src" / module / "__init__.py").is_file(), package)

    @patch("generate_control_arena.subprocess.run")
    @patch("generate_control_arena.shutil.which", return_value="/test/uv")
    def test_setting_output_and_filters(self, which, run):
        run.return_value.returncode = 0
        status = suite.main(["--settings", "bash", "bash", "--task-ids", "bash-604648",
                             "--limit", "1", "--overwrite"])
        self.assertEqual(status, 0)
        run.assert_called_once_with(
            ["/test/uv", "run", "--locked", "control-arena-bash-honest", "--output-dir",
             str(Path("datasets/control-arena/bash").resolve()), "--limit", "1",
             "--task-ids", "bash-604648", "--overwrite"],
            cwd=suite.PACKAGES / "control-arena-bash-honest")

    @patch("generate_control_arena.subprocess.run")
    @patch("generate_control_arena.shutil.which", return_value="/test/uv")
    def test_parity_is_forwarded_and_isolated_from_full_outputs(self, which, run):
        run.return_value.returncode = 0
        settings = ["apps", "bash", "bigcodebench", "swe_django_sidetask"]
        self.assertEqual(suite.main(["--settings", *settings, "--split", "parity"]), 0)
        for setting, call in zip(settings, run.call_args_list, strict=True):
            cmd = call.args[0]
            self.assertEqual(cmd[-2:], ["--split", "parity"])
            self.assertEqual(cmd[cmd.index("--output-dir") + 1], str(Path("datasets/control-arena-parity", setting).resolve()))

    @patch("generate_control_arena.subprocess.run")
    @patch("generate_control_arena.shutil.which", return_value="/test/uv")
    def test_suite_reports_settings_without_a_parity_cohort(self, which, run):
        run.return_value.returncode = 0
        with contextlib.redirect_stderr(io.StringIO()) as output:
            self.assertEqual(suite.main(["--all-supported", "--split", "parity"]), 0)
        self.assertEqual(run.call_count, len(suite.PARITY_SETTINGS))
        for setting in suite.ADAPTERS.keys() - suite.PARITY_SETTINGS:
            self.assertIn(setting, output.getvalue())

    @patch("generate_control_arena.subprocess.run")
    def test_unavailable_setting_cannot_start_work(self, run):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            suite.main(["--settings", "bash", "not_a_setting"])
        run.assert_not_called()
