"""Exercise the Inspect solver and scorer without Docker or live APIs."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from inspect_ai.model import ChatMessageUser, ModelName
from inspect_ai.scorer import Target
from inspect_ai.solver import TaskState

from original import claude_code as agent
from task import olympiad_score
from test_score import mock


class AnswerReadTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "sample.md").write_text("4")
        self.run_dir = root / "run"
        self.grade = self.run_dir / "sample/grading.json"
        self.solve = agent.harbor_claude_code(
            "test", "mock", "unused", 60, str(root), "run", oracle_dir=str(root)
        )
        self.box = AsyncMock()
        self.box.exec.return_value.success = False
        self.enterContext(patch.object(agent, "sandbox", return_value=self.box))

    async def evaluate(self, answer):
        async def read(path, *, text):
            if path != agent.ANSWER_PATH:
                raise PermissionError("optional stream unavailable")
            if isinstance(answer, Exception):
                raise answer
            return answer

        self.box.read_file.side_effect = read
        state = TaskState(
            model=ModelName("mockllm/model"), sample_id="sample", epoch=1,
            input="2+2", messages=[ChatMessageUser(content="2+2")],
            metadata={"task_id": "sample", "problem": "2+2"},
        )
        state = await self.solve(state, AsyncMock())
        return await olympiad_score(str(self.run_dir), mock("C"))(state, Target("4"))

    async def test_missing_empty_and_blank_answers_score_zero(self):
        for answer in (FileNotFoundError(), b"", b"  \n"):
            with self.subTest(answer=answer):
                self.assertEqual((await self.evaluate(answer)).value, 0)
                self.assertEqual(json.loads(self.grade.read_text())["reward"], 0)

    async def test_auxiliary_read_failure_does_not_block_grading(self):
        result = await self.evaluate(b"4")
        self.assertEqual(result.answer, "4")
        self.assertEqual(result.value, 1)
        info = json.loads((self.grade.parent / "agent.json").read_text())
        self.assertTrue(any(agent.STREAM_PATH in e for e in info["read_errors"]))

    async def test_unreadable_answer_is_not_graded(self):
        for error in (PermissionError(), OSError("I/O failure"), TimeoutError()):
            with self.subTest(error=error):
                with self.assertRaises(agent.AgentInfraError) as raised:
                    await self.evaluate(error)
                self.assertIs(raised.exception.__cause__, error)
                self.assertFalse(self.grade.exists())
                log = (self.run_dir / "_infra/sample.jsonl").read_text().splitlines()
                record = json.loads(log[-1])
                self.assertEqual(record["error_name"], "AnswerReadError")
                self.assertIn(type(error).__name__, record["detail"])


if __name__ == "__main__":
    unittest.main()
