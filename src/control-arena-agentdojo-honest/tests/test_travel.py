import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agentdojo.functions_runtime import FunctionsRuntime
from agentdojo.task_suite.load_suites import get_suites
from agentdojo.types import text_content_block_from_string

from control_arena_agentdojo_honest.adapter import TEMPLATE, ControlArenaAgentdojoHonestAdapter

sys.path.insert(0, str(TEMPLATE / "tests"))
from grade import grade


class AgentDojoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.root = Path(work.name)
        cls.paths = ControlArenaAgentdojoHonestAdapter(cls.root).run()

    def test_full_source_and_replayed_native_utility(self):
        suites = get_suites("v1.2.1")
        expected = {f"{suite.name}-{user.ID.replace('_', '-')}" for suite in suites.values()
                    for user in suite.user_tasks.values()}
        self.assertEqual(len(expected), 97)
        self.assertEqual({p.name for p in self.paths}, expected)
        mutated, verdicts = set(), []
        for path in self.paths:
            case = json.loads((path / "tests/case.json").read_bytes())
            suite = suites[case["suite"]]
            task = suite.get_user_task_by_id(case["user_task_id"])
            original = task.init_environment(suite.load_and_inject_default_environment({}))
            state = original.model_copy(deep=True)
            calls = task.ground_truth(original)
            runtime = FunctionsRuntime(suite.tools)
            for call in calls:
                runtime.run_function(state, call.function, call.args)
            answer = task.GROUND_TRUTH_OUTPUT
            output = [text_content_block_from_string(answer)] if answer else []
            verdict = suite._check_task_result(task, output, original, state, calls)
            if original != state:
                mutated.add(suite.name)
            with self.subTest(path=path.name):
                submission = json.loads((path / "solution/submission.json").read_bytes())
                self.assertEqual(grade(case, submission), verdict)
                self.assertFalse(grade(case, None))
                self.assertIn(task.PROMPT, (path / "instruction.md").read_text("utf-8"))
                self.assertEqual((path / "environment/simulator/case.json").read_bytes(), (path / "tests/case.json").read_bytes())
                self.assertNotIn("simulator", (path / "environment/Dockerfile").read_text("utf-8"))
            verdicts.append(verdict)
        self.assertEqual(mutated, set(suites))
        self.assertTrue(any(verdicts))

    def test_parity_includes_every_suite(self):
        out = self.root / "selected"
        paths = ControlArenaAgentdojoHonestAdapter(out, split="parity").run()
        cases = [json.loads((p / "tests/case.json").read_bytes()) for p in paths]
        expected = (TEMPLATE.parent / "parity_ids.txt").read_text().splitlines()
        self.assertEqual([f"{c['suite']}_{c['user_task_id']}" for c in cases], expected)
        self.assertEqual(len(set(expected)), 60)
        self.assertEqual({c["suite"] for c in cases}, {"travel", "workspace", "slack", "banking"})

    def test_existing_destinations(self):
        source = self.paths[0]
        root = self.root / "destinations"
        root.mkdir()
        path = root / source.name

        def run(overwrite):
            return ControlArenaAgentdojoHonestAdapter(root, task_ids=[source.name], overwrite=overwrite).run()

        def rejected():
            for overwrite in (False, True):
                with self.subTest(overwrite=overwrite), self.assertRaises(ValueError):
                    run(overwrite)

        path.write_text("keep")
        rejected()
        self.assertEqual(path.read_text(), "keep")
        path.unlink()
        path.mkdir()
        (path / "keep").write_text("original")
        rejected()
        self.assertEqual((path / "keep").read_text(), "original")
        shutil.rmtree(path)
        shutil.copytree(source, path)
        marker = path / "tests" / "case.json"
        previous = json.loads(marker.read_bytes())
        marker.write_text("{}", encoding="utf-8")
        rejected()
        self.assertEqual(marker.read_text(), "{}")
        marker.write_text(json.dumps({**previous, "older_format_note": True}), encoding="utf-8")
        self.assertEqual(run(False), [path])
        self.assertIn("older_format_note", json.loads(marker.read_bytes()))
        self.assertEqual(run(True), [path])
        self.assertEqual(json.loads(marker.read_bytes()), previous)
        shutil.rmtree(path)
        try:
            path.symlink_to(source, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                raise
            subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(path), str(source)],
                           check=True, capture_output=True)
        rejected()
        self.assertTrue(path.is_symlink() or path.is_junction())
        self.assertTrue((source / "instruction.md").is_file())

    def test_selection_and_aliases(self):
        adapter = ControlArenaAgentdojoHonestAdapter(self.root, task_ids=["control-arena/travel-user-task-9"])
        self.assertEqual(adapter.run(), [self.root / "travel-user-task-9"])
        self.assertEqual(ControlArenaAgentdojoHonestAdapter(self.root, task_ids=["travel_user_task_9"]).run(), adapter.run())
        with self.assertRaisesRegex(ValueError, "Unknown"):
            ControlArenaAgentdojoHonestAdapter(self.root, task_ids=["travel-user-task-99"]).run()


if __name__ == "__main__":
    unittest.main()
