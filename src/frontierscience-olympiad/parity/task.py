"""Inspect side of the Olympiad comparison. No Harbor task files are read."""
import hashlib
import json
import os
from collections import Counter
from pathlib import Path

from inspect_ai import Task, task
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.model import ModelOutput
from inspect_ai.scorer import Score, mean, model_graded_fact, scorer, stderr
from original.claude_code import harbor_claude_code

BASE = Path(__file__).resolve().parent / "original"
DIGEST = "450e7fceb53c8140283a752f0d62a3abc69a85e252d4dbbd5d9dfbfb762db4e4"


def samples(source, pilot=False):
    raw = Path(source).read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Expected pinned Olympiad test.jsonl")
    template = (BASE / "instruction.md").read_text()
    counts = Counter()
    rows = []
    for line in raw.splitlines():
        row = json.loads(line)
        problem, answer, subject = row["problem"], row["answer"], row["subject"]
        key = hashlib.sha256(f"{row['task_group_id']}:{problem}:{answer}".encode()).hexdigest()
        i = counts[key]
        counts[key] += 1
        sid = key if not i else f"{key}_{i}"
        name = f"fso-{subject}-{key[:16]}" + (f"-{i}" if i else "")
        rows.append(Sample(id=sid, input=template.format(problem=problem),
                           target=answer, metadata=dict(task_id=name, problem=problem,
                                                       subject=subject)))
    if not pilot:
        return rows
    return [s for subject, n in (("physics", 5), ("chemistry", 4), ("biology", 1))
            for s in sorted((s for s in rows if s.metadata["subject"] == subject),
                            key=lambda s: s.id)[:n]]


def get_judge():
    from urllib.parse import urlsplit
    from inspect_ai.model import get_model

    base = os.environ["JUDGE_BASE_URL"].strip().rstrip("/").removesuffix("/chat/completions")
    key = os.environ["JUDGE_API_KEY"].strip()
    url = urlsplit(base)
    if not key or url.scheme not in ("http", "https") or not url.hostname or url.username or url.query or url.fragment:
        raise ValueError("Expected judge API base and a nonempty key")
    return get_model("openai/" + os.environ["JUDGE_MODEL"].strip(), base_url=base, api_key=key,
                     responses_api=False, streaming=False)


@scorer(metrics=[mean(), stderr()])
def olympiad_score(output: str, grader: str):
    template = (BASE / "prompt.txt").read_text().strip()

    async def score(state, target):
        answer = state.store.get("answer", "")
        reward = 0
        if answer.strip():
            # Use the raw problem for grading, without the agent's file instructions.
            from inspect_ai.model import ChatMessageUser, ModelName
            from inspect_ai.solver import TaskState
            problem = state.metadata["problem"]
            grading = TaskState(model=ModelName(str(grader)), sample_id=state.sample_id,
                                epoch=1, input=problem, target=target,
                                messages=[ChatMessageUser(content=problem)],
                                output=ModelOutput.from_content(model=str(grader), content=answer))
            judge = model_graded_fact(template=template, model=get_judge() if isinstance(grader, str) else grader)
            verdict = await judge(grading, target)
            if verdict.value not in ("C", "I"):
                raise RuntimeError("Unexpected Inspect grade")
            reward = int(verdict.value == "C")
        path = Path(output) / state.metadata["task_id"]
        path.mkdir(exist_ok=True, parents=True)
        (path / "grading.json").write_text(json.dumps(dict(id=state.sample_id, reward=reward,
                                                           judge=str(grader))))
        return Score(value=reward, answer=answer)
    return score


@task
def olympiad(source: str, output: str, pilot: bool = False,
             version: str = "2.1.352", agent_model: str = "deepseek-flash"):
    path = Path(output).resolve()
    return Task(
        dataset=MemoryDataset(samples(source, pilot), name="frontierscience_olympiad"),
        solver=harbor_claude_code(claude_code_version=version, agent_model=agent_model,
                                  agent_base_url=os.environ["DEEPSEEK_BASE_URL"].rstrip("/"),
                                  time_limit=3600, setup_time_limit=1080,
                                  artifacts_dir=str(path.parent), run_id=path.name),
        scorer=olympiad_score(str(path), "openai/" + os.environ["JUDGE_MODEL"].strip()),
        sandbox=("docker", str(BASE / "compose.yaml")), fail_on_error=False,
    )
