"""Exercise the paired trial without Docker, credentials or model requests."""

import asyncio
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace

from harbor.agents.factory import AgentFactory
from harbor.models.task.task import Task
import pytest

from mmlu import paired
from mmlu.adapter import ANSWER_PATH, DEFAULT_IMAGE, REVISION, Example, write_task


def response(content):
    return json.dumps({"model": paired.SETTINGS["model"],
                       "choices": [{"message": {"content": content}}]}).encode()


@pytest.mark.parametrize("content,score", [("B\r\n", 1), ("B ", 0), (None, 0), ("", 0), ("C", 0)])
def test_pair(tmp_path, monkeypatch, content, score):
    item = Example("sample", 1, "Pick", ("a", "b", "c", "d"), "B")
    write_task(tmp_path, item, REVISION, DEFAULT_IMAGE)
    task = tmp_path / item.name
    folder = tmp_path / "run"
    sent = []

    def send(data):
        sent.append(json.loads(data))
        return response("B" if len(sent) == 1 else content)

    async def create(config):
        assert len(sent) == 1
        trial = config.trials_dir / config.trial_name
        agent = AgentFactory.create_agent_from_config(config.agent, trial / "agent")
        artifact = trial / "artifacts/app/output/answer.txt"

        async def upload_file(source, target):
            assert target == ANSWER_PATH
            artifact.parent.mkdir(parents=True)
            artifact.write_bytes(Path(source).read_bytes())
            (trial / "artifacts/manifest.json").write_text(json.dumps([{
                "source": target, "status": "ok", "type": "file", "destination": "artifacts" + target
            }]))

        async def run():
            await agent.run(Task(config.task.path).instruction, SimpleNamespace(upload_file=upload_file), None)
            grade = run_path(task / "tests/grade.py")["score"]
            reward = grade(artifact.read_bytes(), item.gold.encode())
            return SimpleNamespace(exception_info=None, verifier_environment_mode="separate",
                                   trial_name=config.trial_name, verifier_result=SimpleNamespace(rewards={"reward": reward}))

        return SimpleNamespace(run=run)

    monkeypatch.setattr(paired, "send", send)
    monkeypatch.setattr(paired.Trial, "create", create)
    scores = asyncio.run(paired.pair(item, task, folder))
    assert scores["original"] == 1 and scores["direct"] == score
    original, direct = sent
    assert original.pop("messages") == paired.original.request(item)["messages"]
    instruction = (task / "instruction.md").read_bytes().decode()
    assert direct.pop("messages") == [{"role": "user", "content": instruction}]
    assert ANSWER_PATH in instruction and instruction.endswith("\n")
    assert original == direct == paired.SETTINGS
    assert (folder / "direct/answer.txt").read_bytes() == (content or "").encode()


def test_changed_instruction_stops_before_send(tmp_path, monkeypatch):
    monkeypatch.setattr(paired, "send", lambda _: pytest.fail("Unexpected inference"))
    agent = paired.InstructionAgent(folder=tmp_path, logs_dir=tmp_path,
                                    instruction_sha256=sha256(b"write\n").hexdigest())
    with pytest.raises(ValueError, match="instruction"):
        asyncio.run(agent.run("write", None, None))


def test_no_resampling(tmp_path, monkeypatch):
    body = paired.request("question")
    monkeypatch.setattr(paired, "send", lambda _: response(None))
    assert paired.completion(tmp_path, body) == ""
    monkeypatch.setattr(paired, "send", lambda _: pytest.fail("Repeated inference"))
    assert paired.completion(tmp_path, body) == ""
    with pytest.raises(RuntimeError):
        paired.completion(tmp_path, paired.request("other"))
    (tmp_path / "response.json").unlink()
    with pytest.raises(RuntimeError):
        paired.completion(tmp_path, body)


def test_audit_checks_both_requests_without_inference(tmp_path, monkeypatch):
    monkeypatch.setattr(paired, "send", lambda _: pytest.fail("Unexpected inference"))
    item = Example("sample", 1, "Pick", ("a", "b", "c", "d"), "B")
    write_task(tmp_path, item, REVISION, DEFAULT_IMAGE)
    ref = sha256(paired.canonical(paired.reference(item))).hexdigest()
    direct = sha256(paired.canonical(paired.request(item.instruction))).hexdigest()
    path = tmp_path / "audit.csv"
    rows = ("round,task_id,original_request_sha256,direct_request_sha256,original_answer,"
            "original_reward,direct_answer,direct_reward,grading\n"
            f"1,{item.name},{ref},{direct},B,1,,0,native\n"
            f"2,{item.name},{ref},{direct},B,1,A,0,offline_recovery\n")
    path.write_text(rows)
    paired.audit(path, [item], tmp_path)
    for broken in [rows.replace(direct, ref), rows.replace("B,1", "B,0"),
                   rows.replace("\n2,", "\n1,"), rows.rsplit("\n2,", 1)[0], rows.replace("native", "other")]:
        path.write_text(broken)
        with pytest.raises(ValueError):
            paired.audit(path, [item], tmp_path)
