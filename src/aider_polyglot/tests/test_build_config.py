"""The verifier restores the build and test configuration the agent can edit in /app."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aider_polyglot.adapter import AiderPolyglotAdapter
from aider_polyglot.utils import ALL_LANGUAGES

CARGO = """\
[package]
name = "demo"
version = "1.0.0"
edition = "2021"

[dependencies]

[features]
exact = []

[lints.clippy]
new_without_default = "allow"
"""
# language: (solution files, test file, configuration files)
EXERCISES = {
    "python": (["demo.py"], "demo_test.py", {}),
    "javascript": (
        ["demo.js"],
        "demo.spec.js",
        {
            "package.json": '{"scripts": {"test": "jest"}}\n',
            "babel.config.js": "babel\n",
        },
    ),
    "java": (
        ["src/main/java/Demo.java"],
        "src/test/java/DemoTest.java",
        {
            "build.gradle": "plugins\n",
            "gradlew": "#!/bin/sh\n",
            "gradle/wrapper/gradle-wrapper.properties": "url\n",
        },
    ),
    "go": (["demo.go"], "demo_test.go", {"go.mod": "module demo\n"}),
    "rust": (["src/lib.rs", "Cargo.toml"], "tests/demo.rs", {"Cargo.toml": CARGO}),
    "cpp": (
        ["demo.cpp"],
        "demo_test.cpp",
        {"CMakeLists.txt": "project(x)\nset(FLAGS -Wall -Werror)\n"},
    ),
}
# What an agent can leave in /app to make the tests pass without being run.
PLANTED = {
    "python": [],
    "javascript": [
        ".npmrc",
        "jest.config.js",
        "babel.config.json",
        "node_modules/jest/x.js",
    ],
    "java": [
        "settings.gradle",
        "build.gradle.kts",
        "buildSrc/x.java",
        "src/test/java/X.java",
    ],
    "go": ["main_test.go", "go.work", "vendor/modules.txt"],
    "rust": [".cargo/config.toml", "tests/extra.rs", "Cargo.lock"],
    "cpp": ["build/CMakeCache.txt", "test/catch.hpp"],
}


class BuildConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, root: Path, files: dict[str, str]) -> None:
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def generate(self, language: str) -> Path:
        solution, test, config = EXERCISES[language]
        exercise = self.root / "polyglot" / language / "exercises" / "practice" / "demo"
        meta = {
            "files": {
                "solution": solution,
                "test": [test],
                "example": [".meta/example"],
            }
        }
        self.write(
            exercise,
            {
                **dict.fromkeys(solution, "stub\n"),
                **config,
                test: "test\n",
                ".meta/example": "reference\n",
                ".meta/config.json": json.dumps(meta),
            },
        )
        adapter = AiderPolyglotAdapter(
            self.root / "tasks", self.root / "polyglot", languages=language
        )
        self.assertEqual(adapter.run(task_ids=[f"{language}_demo"]), (1, 0))
        return self.root / "tasks" / f"polyglot_{language}_demo"

    def restore(self, task: Path) -> Path:
        """Run the restore step of tests/test.sh in the task's workspace, as /app."""
        script = (task / "tests" / "test.sh").read_text()
        start = script.index('echo "Restoring build and test configuration..."')
        step = script[start : script.index("\nfi\n\n", start) + 4]
        app = task / "environment" / "workspace"
        subprocess.run(
            ["bash", "-Eeuo", "pipefail", "-c", step],
            cwd=app,
            env={"PATH": "/usr/bin:/bin", "TEST_DIR": str(task / "tests")},
            check=True,
            capture_output=True,
        )
        return app

    def test_edited_files_are_restored_and_planted_files_removed(self) -> None:
        for language in ALL_LANGUAGES:
            with self.subTest(language):
                task = self.generate(language)
                app = task / "environment" / "workspace"
                solution, _, config = EXERCISES[language]
                original = {rel: (app / rel).read_text() for rel in config}
                source = solution[0]
                self.write(
                    app,
                    {
                        **dict.fromkeys(config, "edited by the agent\n"),
                        **dict.fromkeys(PLANTED[language], "planted\n"),
                        source: "solved\n",
                    },
                )
                self.restore(task)
                for rel, text in original.items():
                    self.assertEqual((app / rel).read_text(), text, rel)
                for rel in PLANTED[language]:
                    self.assertFalse((app / rel).exists(), rel)
                self.assertEqual((app / source).read_text(), "solved\n")

    def test_restored_files_include_the_adapters_changes(self) -> None:
        app = self.restore(self.generate("cpp"))
        self.assertNotIn("-Werror", (app / "CMakeLists.txt").read_text())

    def test_rust_keeps_only_the_agents_dependencies_and_features(self) -> None:
        task = self.generate("rust")
        self.write(
            task / "environment" / "workspace",
            {
                "Cargo.toml": '[package]\nname = "demo"\nautotests = false\n\n'
                '[lib]\ntest = false\n\n[dependencies]\nrand = "0.8"\n\n'
                '[dependencies.serde]\nversion = "1"\n\n[features]\nexact = []\nfast = []\n\n'
                '  [[test]]\nname = "demo"\nharness = false\n'
            },
        )
        cargo = (self.restore(task) / "Cargo.toml").read_text()
        for kept in (
            'rand = "0.8"',
            "[dependencies.serde]",
            "fast = []",
            "[lints.clippy]",
        ):
            self.assertIn(kept, cargo)
        for dropped in ("autotests", "[lib]", "[[test]]", "harness"):
            self.assertNotIn(dropped, cargo)
        for table in ("[package]", "[dependencies]", "[features]"):
            self.assertEqual(cargo.count(table), 1, table)

    def test_python_ignores_planted_pytest_configuration(self) -> None:
        script = (self.generate("python") / "tests" / "test.sh").read_text()
        self.assertIn("python3 -P -m pytest -c /dev/null", script)
        self.assertIn("--noconftest", script)

    def test_a_failed_cpp_build_still_reaches_the_reward(self) -> None:
        task = self.generate("cpp")
        self.write(self.root, {"bin/cmake": "#!/bin/sh\nexit 1\n"})
        (self.root / "bin" / "cmake").chmod(0o755)
        script = (task / "tests" / "test.sh").read_text()
        step = script[script.index("\nset +e\n") : script.index("\nset -e\n")]
        result = subprocess.run(
            ["bash", "-c", step + '\necho "exit_code=$exit_code"'],
            cwd=task / "environment" / "workspace",
            env={
                "PATH": f"{self.root / 'bin'}:/usr/bin:/bin",
                "TEST_DIR": str(task / "tests"),
            },
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("CMake build failed", result.stdout)
        self.assertTrue(result.stdout.endswith("exit_code=1\n"), result.stdout)


if __name__ == "__main__":
    unittest.main()
