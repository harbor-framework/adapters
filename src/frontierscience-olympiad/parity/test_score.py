"""Offline cross-check. No completion or judge API is called."""
import asyncio
import runpy
import sys
import tempfile
from pathlib import Path

from inspect_ai.model import ChatMessageUser, ModelName, ModelOutput, get_model
from inspect_ai.scorer import Target
from inspect_ai.solver import TaskState
from task import samples, olympiad_score


def mock(letter):
    name = "mockllm/model"
    output = ModelOutput.from_content(model=name, content="GRADE: " + letter)
    return get_model(name, custom_outputs=[output])


async def main():
    sample = samples(sys.argv[1])[0]
    grade = runpy.run_path(str(Path(sys.argv[2]) / sample.metadata["task_id"] /
                               "tests/grade.py"))["grade"]
    state = TaskState(model=ModelName("mockllm/model"), sample_id=sample.id, epoch=1,
                      input=sample.input, messages=[ChatMessageUser(content=sample.input)],
                      metadata=sample.metadata)
    with tempfile.TemporaryDirectory() as folder:
        for answer, letter, expected in [("", "C", 0), ("test", "C", 1), ("test", "I", 0)]:
            state.store.set("answer", answer)
            result = await olympiad_score(folder, mock(letter))(state, Target(sample.target))
            assert result.value == expected
            if answer:
                assert await grade(answer, mock(letter)) == expected
    print("Inspect and Harbor mock grading OK")


if __name__ == "__main__":
    asyncio.run(main())
