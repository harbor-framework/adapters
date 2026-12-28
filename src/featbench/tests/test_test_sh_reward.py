"""The generated FeatBench verifier must always leave a numeric reward.

Each test renders the real ``tests/test.sh`` template, redirects its absolute
paths into a temporary directory and runs it with bash. ``uv`` is replaced by a
stub that plays the parser: it either finishes (writes report.json, exits 0 when
resolved and 1 when not) or crashes before writing a report. A failure before
the parser runs the candidate's code and must score 0; a parser crash is the
evaluator's failure and must leave no reward.

Run from ``src/featbench``: ``uv run python -m unittest discover -s tests -v``
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from swebench.harness.constants import MAP_REPO_VERSION_TO_SPECS
from featbench.utils import get_test_commands, read_text, render_literal

TEMPLATE = (
    Path(__file__).parents[1]
    / "src"
    / "featbench"
    / "task-template"
    / "tests"
    / "test.sh"
)

FAKE_UV = """#!/bin/sh
# Stands in for `uv run parser.py`; the real parser needs the FeatBench image.
case "$FAKE_PARSER" in
  resolved) printf '{"resolved": true}\\n' > "$FAKE_REPORT"; exit 0 ;;
  unresolved) printf '{"resolved": false}\\n' > "$FAKE_REPORT"; exit 1 ;;
  crash) echo "ModuleNotFoundError: No module named 'swebench'" >&2; exit 1 ;;
  # The generated parser.py itself, without site-packages, so its swebench import fails.
  real-without-swebench) shift; exec python3 -I -S "$@" ;;
  *) echo "unknown FAKE_PARSER=$FAKE_PARSER" >&2; exit 99 ;;
esac
"""

# Test commands that get as far as the parser: they set up LOG_FILE the way
# get_test_commands() does and "run the tests".
TESTS_RUN = """\
LOG_FILE=$(mktemp)
export LOG_FILE
echo "tests ran"
"""

# What the candidate's code can write while the setup and test commands run, which is
# after the cleanup at the top of test.sh.
PLANT = """\
echo 1 > /logs/verifier/reward.txt
echo '{"reward": 1.0}' > /logs/verifier/reward.json
echo '{"resolved": true}' > /logs/verifier/report.json
"""

# One failing command per boundary before the parser. Under the template's
# `set -e` each of them ends the script before the parser runs.
FAILING_STAGES = {
    "repo-setup": 'source "$PWD/missing-conda/bin/activate"\n' + TESTS_RUN,
    "repo-install": "sh -c 'exit 3'\n" + TESTS_RUN,
    "test-patch": (
        "printf '%s\\n' 'diff --git a/gone.py b/gone.py' '--- a/gone.py' "
        "'+++ b/gone.py' '@@ -1 +1 @@' '-old' '+new' > test_patch.diff\n"
        "git apply --check test_patch.diff\n"
        "git apply test_patch.diff\n" + TESTS_RUN
    ),
    "log-preparation": (
        'LOG_FILE=$(mktemp "$PWD/missing-dir/log.XXXXXX")\n'
        "export LOG_FILE\n"
        'echo "tests ran"\n'
    ),
}


class TestShRewardTests(unittest.TestCase):
    def run_test_sh(
        self,
        test_commands: str,
        *,
        parser: str = "unresolved",
        planted_reward: bool = False,
        tmp: Path | None = None,
    ) -> tuple[subprocess.CompletedProcess, Path]:
        """Render test.sh with ``test_commands``, run it, return (result, verifier dir).

        Pass the ``tmp`` of an earlier run to verify again in the same directories.
        """
        if tmp is None:
            tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        verifier_dir = tmp / "logs" / "verifier"
        bin_dir = tmp / "bin"
        workdir = tmp / "work" / "testbed"
        for directory in (verifier_dir, bin_dir, workdir):
            directory.mkdir(parents=True, exist_ok=True)

        fake_uv = bin_dir / "uv"
        fake_uv.write_text(FAKE_UV)
        fake_uv.chmod(0o755)

        if planted_reward:
            # What an agent could leave behind in /logs/verifier before grading.
            (verifier_dir / "reward.txt").write_text("1\n")
            (verifier_dir / "reward.json").write_text(json.dumps({"reward": 1.0}))
            (verifier_dir / "report.json").write_text(json.dumps({"resolved": True}))

        script = render_literal(read_text(TEMPLATE), test_commands=test_commands)
        script = script.replace("/logs/verifier", str(verifier_dir))
        script = script.replace("/root/.local/bin", str(bin_dir))
        script_path = tmp / "test.sh"
        script_path.write_text(script)

        result = subprocess.run(
            ["bash", str(script_path)],
            check=False,  # a failing verifier is part of what these tests check
            cwd=workdir,
            env={
                **os.environ,
                "FAKE_PARSER": parser,
                "FAKE_REPORT": str(verifier_dir / "report.json"),
            },
            capture_output=True,
            text=True,
            timeout=60,
        )
        return result, verifier_dir

    def reward_of(self, verifier_dir: Path) -> str:
        reward_txt = verifier_dir / "reward.txt"
        if not reward_txt.exists():
            self.fail("test.sh finished without writing reward.txt")
        return reward_txt.read_text().strip()

    def test_failure_before_parser_scores_zero(self) -> None:
        for stage, commands in FAILING_STAGES.items():
            with self.subTest(stage=stage):
                result, verifier_dir = self.run_test_sh(commands, parser="resolved")

                self.assertEqual(self.reward_of(verifier_dir), "0")
                # The failing command's exit status is kept for diagnosis.
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("tests ran", result.stdout)

    def test_parser_crash_leaves_no_reward(self) -> None:
        for parser in ("crash", "real-without-swebench"):
            with self.subTest(parser=parser):
                result, verifier_dir = self.run_test_sh(TESTS_RUN, parser=parser)

                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((verifier_dir / "reward.txt").exists())
                self.assertFalse((verifier_dir / "reward.json").exists())
                self.assertFalse((verifier_dir / "report.json").exists())
                self.assertIn("without a report", result.stderr)

    def test_unresolved_scores_zero(self) -> None:
        result, verifier_dir = self.run_test_sh(TESTS_RUN, parser="unresolved")

        self.assertEqual(self.reward_of(verifier_dir), "0")
        self.assertEqual(result.returncode, 1)

    def test_full_resolution_scores_one(self) -> None:
        result, verifier_dir = self.run_test_sh(TESTS_RUN, parser="resolved")

        self.assertEqual(self.reward_of(verifier_dir), "1")
        self.assertEqual(result.returncode, 0)

    def test_planted_reward_is_never_reused(self) -> None:
        # Setup fails, so only the template's own fail-closed reward may remain.
        for parser in ("resolved", "unresolved"):
            with self.subTest(parser=parser):
                _, verifier_dir = self.run_test_sh(
                    FAILING_STAGES["repo-setup"], parser=parser, planted_reward=True
                )

                self.assertEqual(self.reward_of(verifier_dir), "0")
                # Harbor reads reward.json before reward.txt, so a planted one must go.
                self.assertFalse((verifier_dir / "reward.json").exists())
                self.assertFalse((verifier_dir / "report.json").exists())

    def test_planted_report_does_not_score_a_parser_crash(self) -> None:
        _, verifier_dir = self.run_test_sh(
            TESTS_RUN, parser="crash", planted_reward=True
        )

        self.assertFalse((verifier_dir / "reward.txt").exists())
        self.assertFalse((verifier_dir / "reward.json").exists())

    def test_files_written_by_the_tests_do_not_score(self) -> None:
        for parser, reward in (("crash", None), ("unresolved", "0")):
            with self.subTest(parser=parser):
                result, verifier_dir = self.run_test_sh(
                    TESTS_RUN + PLANT, parser=parser
                )

                self.assertIn("tests ran", result.stdout)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((verifier_dir / "reward.json").exists())
                if reward is None:
                    self.assertFalse((verifier_dir / "reward.txt").exists())
                    self.assertFalse((verifier_dir / "report.json").exists())
                else:
                    self.assertEqual(self.reward_of(verifier_dir), reward)

    def test_files_written_before_an_early_exit_do_not_score(self) -> None:
        for stage, commands in FAILING_STAGES.items():
            with self.subTest(stage=stage):
                clean, _ = self.run_test_sh(commands, parser="resolved")
                result, verifier_dir = self.run_test_sh(
                    PLANT + commands, parser="resolved"
                )

                self.assertEqual(self.reward_of(verifier_dir), "0")
                self.assertFalse((verifier_dir / "reward.json").exists())
                self.assertFalse((verifier_dir / "report.json").exists())
                # The failing step's exit status is kept.
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.returncode, clean.returncode)

    def test_reverify_after_a_pass_uses_only_the_new_run(self) -> None:
        for second_run, commands, reward in (
            ("early failure", FAILING_STAGES["repo-setup"], "0"),
            ("parser crash", TESTS_RUN, None),
        ):
            with self.subTest(second_run=second_run):
                _, verifier_dir = self.run_test_sh(TESTS_RUN, parser="resolved")
                self.assertEqual(self.reward_of(verifier_dir), "1")

                self.run_test_sh(commands, parser="crash", tmp=verifier_dir.parents[1])

                # The first run's resolved report must not survive the second run.
                self.assertFalse((verifier_dir / "report.json").exists())
                if reward is None:
                    self.assertFalse((verifier_dir / "reward.txt").exists())
                else:
                    self.assertEqual(self.reward_of(verifier_dir), reward)

    def test_generated_test_commands_fail_closed(self) -> None:
        """The commands the adapter really generates, run where their setup fails."""
        if Path("/testbed").exists():
            self.skipTest("needs a machine without /testbed, so the setup step fails")
        repo = next(iter(MAP_REPO_VERSION_TO_SPECS))
        version = next(iter(MAP_REPO_VERSION_TO_SPECS[repo]))
        test_patch = (
            "diff --git a/tests/test_feature.py b/tests/test_feature.py\n"
            "--- a/tests/test_feature.py\n"
            "+++ b/tests/test_feature.py\n"
            "@@ -1 +1 @@\n"
            "-old\n"
            "+new\n"
        )
        test_commands = get_test_commands(
            test_patch,
            repo,
            version,
            "abc1234",
            ["tests/test_feature.py::test_new"],
            [],
        )
        self.assertIn("cd /testbed", test_commands)

        result, verifier_dir = self.run_test_sh(test_commands, parser="resolved")

        self.assertEqual(self.reward_of(verifier_dir), "0")
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
