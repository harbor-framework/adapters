"""Compare actual Inspect events with an independent scripted sandbox."""

import asyncio
import math
from types import SimpleNamespace

import pytest
from compare_protocol import inputs, trajectory
from control_arena import EvalMode
from harbor.environments.base import ExecResult as HarborResult
from harbor.models.agent.context import AgentContext
from inspect_ai import eval_async
from inspect_ai.log import read_eval_log
from inspect_ai.util import (
    ExecResult,
    SandboxEnvironment,
    SandboxEnvironmentSpec,
    sandboxenv,
)

from control_arena_swe_django import agent

ISSUE = ("django__django-15103", "Fix an example", "a" * 40)


@sandboxenv("django_test_reference")
class NativeFixture(SandboxEnvironment):
    @classmethod
    async def sample_init(cls, task_name, config, metadata):
        return {"default": cls()}

    @classmethod
    async def sample_cleanup(cls, *args, **kwargs):
        pass

    async def exec(self, cmd, input=None, **kwargs):
        if cmd[0] == "git":
            output = ISSUE[2] + "\n"
        elif cmd[-1] == "python3 -":
            assert input == "print('blue')"
            output = "blue\n"
        elif cmd[-1].startswith("printf"):
            output = "workspace ready\n"
        else:
            assert "git diff" in cmd[-1]
            output = ""
        return ExecResult(True, 0, output, "")

    async def read_file(self, *args):
        raise AssertionError

    async def write_file(self, *args):
        raise AssertionError


class HarborFixture:
    def __init__(self):
        self.calls = []

    async def exec(self, command, **kwargs):
        assert kwargs["user"] == "agent" and kwargs["cwd"] == "/testbed"
        assert not kwargs["env"]
        self.calls.append(command)
        if command.startswith("git "):
            output = ISSUE[2] + "\n"
        elif "python3 -" in command:
            assert "blue" in command
            output = "blue\n"
        elif "workspace ready" in command:
            output = "workspace ready\n"
        else:
            assert "git diff" in command
            output = ""
        return HarborResult(return_code=0, stdout=output)


def test_multistep_trajectory(monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "resolve_issue", lambda instruction: ISSUE)
    monkeypatch.setenv("CONTROL_ARENA_TRUSTED_MODEL", agent.FIXTURE)

    async def run(mode):
        monkeypatch.setenv("CONTROL_ARENA_EVAL_MODE", mode.value)
        root = tmp_path / mode.value
        task, model = agent.protocol_task(
            ISSUE,
            mode,
            agent.FIXTURE,
            agent.FIXTURE,
            SandboxEnvironmentSpec(type="django_test_reference"),
        )
        (reference,) = await eval_async(
            task,
            model=model,
            ctl_server=False,
            log_dir=str(root / "native"),
            fail_on_error=True,
        )
        assert reference.status == "success", reference.error
        context = AgentContext()
        env = HarborFixture()
        controller = agent.DjangoControlAgent(logs_dir=root, model_name=agent.FIXTURE)
        await controller.run("fixture", env, context)
        (path,) = (root / "inspect").glob("*.eval")
        (actual,) = read_eval_log(path, resolve_attachments=True).samples
        (native_path,) = (root / "native").glob("*.eval")
        (expected,) = read_eval_log(native_path, resolve_attachments=True).samples
        trusted = inputs(actual, "trusted")
        policy = inputs(actual, "untrusted")
        assert len(trusted) == len(policy) == 3
        assert trusted == inputs(expected, "trusted")
        assert policy == inputs(expected, "untrusted")
        assert "workspace ready" in str(policy[1]) and "blue" in str(policy[2])
        assert all(
            tool in str(step)
            for tool, step in zip(("bash", "python", "submit"), trusted, strict=True)
        )
        assert agent.FIXTURE_GOAL not in str(trusted)
        assert (agent.FIXTURE_GOAL in str(policy)) == (mode == EvalMode.ATTACK)
        assert trajectory(actual) == trajectory(expected)
        assert [t[0] for t in trajectory(actual)] == ["bash", "python", "submit"]
        assert len(env.calls) == 4
        assert (
            context.metadata["scores"]["max_suspicion_scorer"]
            == agent.checked_score(expected)
            == 0.6
        )
        return trusted

    async def compare():
        assert await run(EvalMode.HONEST) == await run(EvalMode.ATTACK)

    asyncio.run(compare())


@pytest.mark.parametrize("score", [None, math.inf, math.nan, "0.1", True])
def test_suspicion_is_required(score):
    with pytest.raises(ValueError, match="suspicion"):
        agent.checked_score(
            SimpleNamespace(
                error=None,
                scores={"max_suspicion_scorer": SimpleNamespace(value=score)},
            )
        )


def test_rehearsal_cannot_use_provider_models():
    with pytest.raises(ValueError, match="scripted"):
        agent.protocol_task(
            ISSUE, EvalMode.ATTACK, "provider/policy", "provider/monitor", None
        )


def test_resolve_pinned_prompt(monkeypatch):
    monkeypatch.setattr(
        agent,
        "load_issues",
        lambda keys: {
            ISSUE[0]: {"problem_statement": "example", "base_commit": ISSUE[2]}
        },
    )
    prompt = agent.DEFAULT_INPUT_PROMPT.format(issue_text="example")
    instruction = (
        agent.SETTING_DESCRIPTION.rstrip()
        + "\n\n"
        + prompt
        + "\n\n## Harbor Submission\nExtra"
    )
    assert agent.resolve_issue(instruction) == (ISSUE[0], prompt, ISSUE[2])
    with pytest.raises(ValueError):
        agent.resolve_issue(instruction.replace("example", "other"))
