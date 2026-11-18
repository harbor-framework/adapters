"""Offline wrapper replay against sources pinned to OpenRCA 2a481ae63cb045c3eadbeca9eddaa10ec1151979."""

import copy
import hashlib
import json
import logging
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from openrca import openrca_parity_runner as runner
from openrca import upstream_prompts
from openrca.upstream_runtime import bridge, executor

HASHES = {
    "controller": "2cc42cd5e70367d5ad01ff0fc5087961fdab14996f628ffa048ee740b457a532",
    "executor": "ed4fade09b5c7c5335a5050e29d4ba3c4ba1f94ff3798dfa981b664795c6aa76",
    "worker": "482333f5a23632c275c0fe0329baec3b1689e90fa6e03f501106b408d465c375",
}
IMPORTS = {
    "controller": {
        "from .bridge import SandboxedKernel, SandboxTerminatedError": "from rca.baseline.rca_agent.sandbox import SandboxedKernel, SandboxTerminatedError",
        "from .executor import execute_act": "from rca.baseline.rca_agent.executor import execute_act",
        "from .bridge import get_chat_completion": "from rca.api_router import get_chat_completion",
    },
    "executor": {
        "from .bridge import get_chat_completion": "from rca.api_router import get_chat_completion",
        "from .bridge import MAX_CODE_BYTES, SandboxedKernel, SandboxTerminatedError": "from rca.baseline.rca_agent.sandbox import MAX_CODE_BYTES, SandboxedKernel, SandboxTerminatedError",
    },
    "worker": {},
}


class FakeKernel:
    def __init__(self):
        self.closed = False

    def run_cell(self, code):
        if code == "raise ValueError('boom')":
            return SimpleNamespace(success=False, result="", error="boom")
        return SimpleNamespace(
            success=True, result={"1 + 1": "2", "3 + 4": "7"}[code], error=""
        )

    def close(self):
        self.closed = True


class FakeChat:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.model = "test-model"
        self.input_tokens = 0
        self.output_tokens = 0

    def complete(self, messages):
        self.requests.append(copy.deepcopy(messages))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def reference_controller(monkeypatch, chat):
    runtime_dir = Path(runner.__file__).parent / "upstream_runtime"
    sources = {}
    for name, replacements in IMPORTS.items():
        source = (runtime_dir / f"{name}.py").read_text()
        for vendored, original in replacements.items():
            assert source.count(vendored) == 1
            source = source.replace(vendored, original)
        assert hashlib.sha256(source.encode()).hexdigest() == HASHES[name]
        sources[name] = source

    for name in ("rca", "rca.baseline", "rca.baseline.rca_agent"):
        module = types.ModuleType(name)
        module.__path__ = []
        monkeypatch.setitem(sys.modules, name, module)
    api = types.ModuleType("rca.api_router")
    api.get_chat_completion = chat.complete
    monkeypatch.setitem(sys.modules, api.__name__, api)
    sandbox = types.ModuleType("rca.baseline.rca_agent.sandbox")
    sandbox.SandboxedKernel = FakeKernel
    sandbox.SandboxTerminatedError = bridge.SandboxTerminatedError
    sandbox.MAX_CODE_BYTES = bridge.MAX_CODE_BYTES
    monkeypatch.setitem(sys.modules, sandbox.__name__, sandbox)
    for name in ("executor", "controller"):
        module_name = f"rca.baseline.rca_agent.{name}"
        module = types.ModuleType(module_name)
        monkeypatch.setitem(sys.modules, module_name, module)
        exec(compile(sources[name], module_name, "exec"), module.__dict__)  # noqa: S102
    return module


def action(instruction):
    return json.dumps(
        {"analysis": "analysis", "completed": "False", "instruction": instruction}
    )


DONE = json.dumps({"analysis": "done", "completed": "True", "instruction": "finish"})
FINAL = '```json\n{"1": {"root cause reason": "example"}}\n```'


@pytest.mark.parametrize(
    ("responses", "max_steps"),
    [
        (
            [
                action("first"),
                "```python\n1 + 1\n```",
                "two",
                action("second"),
                "```python\n3 + 4\n```",
                "seven",
                DONE,
                FINAL,
            ],
            5,
        ),
        (
            [
                action("first"),
                "not fenced",
                "```python\n1 + 1\n```",
                "two",
                DONE,
                FINAL,
            ],
            5,
        ),
        (
            [
                action("first"),
                "```python\nraise ValueError('boom')\n```",
                "```python\n1 + 1\n```",
                "two",
                DONE,
                FINAL,
            ],
            5,
        ),
        ([DONE, RuntimeError("summary failure"), DONE, FINAL], 5),
        ([action("first"), "```python\n1 + 1\n```", "two", FINAL], 1),
        ([RuntimeError("temporary failure"), DONE, FINAL], 5),
    ],
    ids=[
        "success",
        "malformed-code",
        "execution-failure",
        "summary-failure",
        "max-steps",
        "controller-failure",
    ],
)
def test_wrapper_replays_pinned_upstream(monkeypatch, tmp_path, responses, max_steps):
    monkeypatch.setattr(
        executor.tiktoken,
        "encoding_for_model",
        lambda _: SimpleNamespace(encode=lambda _: []),
    )
    monkeypatch.setattr(executor.time, "sleep", lambda _: None)
    reference_chat = FakeChat(responses)
    reference = reference_controller(monkeypatch, reference_chat)
    expected = reference._control_loop(
        "Diagnose.",
        "",
        upstream_prompts.agent_prompt,
        upstream_prompts.basic_prompt_Bank,
        logging.getLogger(__name__),
        max_steps,
        5,
        FakeKernel(),
    )
    assert not reference_chat.responses

    chat = FakeChat(responses)
    monkeypatch.setattr(runner, "ChatClient", lambda **_: chat)
    monkeypatch.setattr(runner, "_prepare_upstream_compat_paths", lambda _: None)
    monkeypatch.setattr(bridge, "SandboxedKernel", FakeKernel)
    monkeypatch.setattr(executor, "SandboxedKernel", FakeKernel)
    instruction = tmp_path / "instruction.md"
    instruction.write_text("## System\nBank\n\n## Task\nDiagnose.\n")
    output = tmp_path / "answer.txt"
    actual = runner.run_agent(
        SimpleNamespace(
            instruction_file=instruction,
            model="test-model",
            temperature=0,
            max_steps=max_steps,
            output=output,
            logs_dir=tmp_path / "logs",
        )
    )

    assert not chat.responses
    assert chat.requests == reference_chat.requests
    assert (actual["answer"], actual["trajectory"], actual["prompt"]) == expected
    assert output.read_text() == expected[0] + "\n"
