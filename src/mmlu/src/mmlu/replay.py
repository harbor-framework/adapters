"""Submit the planned control answer in the isolated agent environment."""

from hashlib import sha256
import json
from pathlib import Path
from shlex import quote

from harbor.agents.base import BaseAgent


class AnswerReplayAgent(BaseAgent):
    def __init__(self, *, answers_path, **kwargs):
        super().__init__(**kwargs)
        self.answers = json.loads(Path(answers_path).read_bytes())

    @staticmethod
    def name():
        return "mmlu-answer-replay"

    def version(self):
        return "0.1.0"

    async def setup(self, environment):
        pass

    async def run(self, instruction, environment, context):
        answer = quote(self.answers[sha256(instruction.encode()).hexdigest()])
        result = await environment.exec(
            command='test "$(id -u)" -eq 1001 && test ! -e /tests/gold.txt && test ! -e /solution/solve.sh '
                    '&& test ! -e /app/output/answer.txt '
                    f"&& printf '%s' {answer} > /app/output/answer.txt",
        )
        if result.return_code != 0:
            raise RuntimeError("Replay requires a fresh submission path and a private verifier and Oracle")
