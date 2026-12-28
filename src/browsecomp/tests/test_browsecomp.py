from __future__ import annotations

import base64
import csv
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import random
import subprocess
import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
import yaml

from harbor.agents.factory import AgentFactory
from harbor.models.agent.context import AgentContext
from harbor.models.job.config import JobConfig
from harbor.models.task.task import Task
from harbor.models.task.config import NetworkMode, TaskConfig
from harbor.models.trial.config import AgentConfig as TrialAgentConfig
from harbor.models.task.verifier_mode import VerifierEnvironmentMode

ADAPTER_SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(ADAPTER_SRC))

from browsecomp import runtime  # noqa: E402
from browsecomp.adapter import BrowseCompAdapter  # noqa: E402
from browsecomp.official import (  # noqa: E402
    GRADER_PATTERN,
    GRADER_TEMPLATE,
    OFFICIAL_CANDIDATE_MAX_TOKENS,
    OFFICIAL_CANDIDATE_MODEL,
    OFFICIAL_CANDIDATE_TEMPERATURE,
    OFFICIAL_SAMPLE_SEED,
    OFFICIAL_SOURCE_REVISION,
    OFFICIAL_SYSTEM_MESSAGE,
    QUERY_TEMPLATE,
    derive_key,
    decrypt,
    parse_grader_response,
)
from browsecomp import audit, main as cli, reference_agent  # noqa: E402
from browsecomp.reference_agent import BrowseCompReferenceAgent  # noqa: E402


def _encrypt(plaintext: str, password: str) -> str:
    value = plaintext.encode()
    key = derive_key(password, len(value))
    ciphertext = bytes(a ^ b for a, b in zip(value, key, strict=True))
    return base64.b64encode(ciphertext).decode()


def _write_synthetic_dataset(path: Path, size: int = 4) -> list[dict[str, str]]:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for index in range(1, size + 1):
        password = f"synthetic-password-{index}"
        rows.append(
            {
                "problem": _encrypt(f"Synthetic question {index}?", password),
                "answer": _encrypt(f"Synthetic answer {index}", password),
                "problem_topic": f"topic-{index}",
                "canary": password,
            }
        )

    output = io.StringIO(newline="")
    writer = csv.DictWriter(
        output, fieldnames=["problem", "answer", "problem_topic", "canary"]
    )
    writer.writeheader()
    writer.writerows(rows)
    path.write_text(output.getvalue(), encoding="utf-8")
    return rows


def _adapter(tmp_path: Path, **kwargs: Any) -> BrowseCompAdapter:
    dataset_path = tmp_path / "browsecomp.csv"
    _write_synthetic_dataset(dataset_path)
    return BrowseCompAdapter(
        output_dir=tmp_path / "tasks",
        dataset_source=dataset_path,
        verify_dataset=False,
        **kwargs,
    )


def _runtime_task(tmp_path: Path) -> Path:
    adapter = _adapter(tmp_path, limit=1)
    scaffold = adapter.run()[0]
    return runtime.prepare_task(
        scaffold,
        tmp_path / "private",
        adapter.decrypt_row(adapter.load_rows(), 1),
        oracle=True,
    )


def _load_grader_module() -> Any:
    grader_path = ADAPTER_SRC / "browsecomp/task-template/tests/grader.py"
    spec = importlib.util.spec_from_file_location(
        "browsecomp_template_grader", grader_path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_official_decryption_round_trip() -> None:
    password = "synthetic-canary"
    plaintext = "A Unicode answer: café 東京"

    assert decrypt(_encrypt(plaintext, password), password) == plaintext


def test_grader_parser_applies_upstream_capture_group_fix() -> None:
    assert parse_grader_response("correct: yes") == "yes"
    assert parse_grader_response("correct: no") == "no"
    assert parse_grader_response("Correct: yes") == "no"
    assert parse_grader_response("unparseable") == "no"


def test_official_prompts_match_pinned_openai_source() -> None:
    assert hashlib.sha256(QUERY_TEMPLATE.encode()).hexdigest() == (
        "6990664d8e2ac329133e805515199d65f943c128aba9a3af9727fcf1dd32264f"
    )
    assert hashlib.sha256(GRADER_TEMPLATE.encode()).hexdigest() == (
        "0f0023ee579b8c134f1834ed8952778b9e01460e31d47c242ee3629da9d44835"
    )


def test_official_examples_sampling_matches_random_seed_zero(tmp_path: Path) -> None:
    adapter = _adapter(tmp_path, examples=3)
    indices = adapter.select_indices(4)
    expected = random.Random(OFFICIAL_SAMPLE_SEED).sample(range(1, 5), 3)

    assert indices == expected


def test_zero_examples_matches_official_full_dataset_behavior(tmp_path: Path) -> None:
    adapter = _adapter(tmp_path, examples=0)

    assert adapter.select_indices(4) == [
        1,
        2,
        3,
        4,
    ]


@pytest.mark.parametrize("selection", [["--split", "parity"], ["--examples", "30"]])
def test_cli_generates_recorded_parity_subset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, selection: list[str]
) -> None:
    dataset_path = tmp_path / "synthetic.csv"
    _write_synthetic_dataset(dataset_path, size=1266)
    monkeypatch.setattr(
        cli,
        "BrowseCompAdapter",
        lambda **kwargs: BrowseCompAdapter(**kwargs, verify_dataset=False),
    )
    output = tmp_path / "tasks"

    assert (
        cli.main(
            [
                "--dataset-path",
                str(dataset_path),
                "--output-dir",
                str(output),
                *selection,
            ]
        )
        == 0
    )
    assert sorted(path.name for path in output.iterdir()) == sorted(
        f"browsecomp-{index:04d}"
        for index in random.Random(0).sample(range(1, 1267), 30)
    )


@pytest.mark.parametrize(
    ("conflict", "error"),
    [
        (["--examples", "30"], SystemExit),
        (["--limit", "1"], ValueError),
        (["--task-ids", "1"], ValueError),
    ],
)
def test_parity_split_rejects_conflicting_selection(
    monkeypatch: pytest.MonkeyPatch, conflict: list[str], error: type[BaseException]
) -> None:
    def unexpected_run(self: BrowseCompAdapter) -> None:
        pytest.fail("Conflicting selection must fail before downloading the dataset")

    monkeypatch.setattr(BrowseCompAdapter, "run", unexpected_run)
    with pytest.raises(error):
        cli.main(["--split", "parity", *conflict])


def test_original_runner_rejects_unpatched_source_before_api_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_path = tmp_path / "browsecomp_eval.py"
    source_path.write_text('return match.group(0) if match else "no"\n')
    monkeypatch.setitem(
        sys.modules,
        "simple-evals.browsecomp_eval",
        SimpleNamespace(__file__=source_path),
    )
    monkeypatch.setitem(
        sys.modules,
        "simple-evals.sampler.chat_completion_sampler",
        SimpleNamespace(ChatCompletionSampler=object),
    )
    spec = importlib.util.spec_from_file_location(
        "parity_original_gpt56", ADAPTER_SRC.parent / "parity_original_gpt56.py"
    )
    assert spec is not None and spec.loader is not None
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)

    with pytest.raises(SystemExit, match="simple-evals-grader.patch"):
        runner.main()


def test_official_thirty_example_subset_is_stable(tmp_path: Path) -> None:
    adapter = BrowseCompAdapter(
        output_dir=tmp_path,
        examples=30,
        verify_dataset=False,
    )
    assert adapter.select_indices(1266) == [
        789,
        862,
        83,
        531,
        1048,
        996,
        830,
        622,
        977,
        734,
        1195,
        448,
        1034,
        286,
        578,
        287,
        195,
        514,
        1091,
        1233,
        301,
        636,
        203,
        152,
        677,
        967,
        1147,
        207,
        725,
        890,
    ]


def test_generate_task_preserves_official_protocol(tmp_path: Path) -> None:
    task_dir = _runtime_task(tmp_path)

    instruction = (task_dir / "instruction.md").read_text(encoding="utf-8")
    expected_query = QUERY_TEMPLATE.format(Question="Synthetic question 1?")
    assert instruction == expected_query
    assert not instruction.endswith("\n")
    assert "Synthetic answer 1" not in instruction

    ground_truth = json.loads(
        (task_dir / "tests/ground_truth.json").read_text(encoding="utf-8")
    )
    assert ground_truth == {
        "question": "Synthetic question 1?",
        "correct_answer": "Synthetic answer 1",
    }

    protocol = json.loads(
        (task_dir / "tests/official_protocol.json").read_text(encoding="utf-8")
    )
    assert protocol["grader_template"] == GRADER_TEMPLATE
    assert protocol["grader_pattern"] == GRADER_PATTERN
    assert protocol["grader_model"] == "gpt-4.1-2025-04-14"
    assert protocol["temperature"] == 0.5
    assert protocol["max_tokens"] == 2048
    assert protocol["upstream_candidate_model"] == "gpt-4.1-2025-04-14"
    assert protocol["upstream_candidate_temperature"] == 0.5
    assert protocol["upstream_candidate_max_tokens"] == 2048

    config = TaskConfig.model_validate_toml(
        (task_dir / "task.toml").read_text(encoding="utf-8")
    )
    assert config.schema_version == "1.0"
    assert config.task is not None
    assert config.task.name == "openai/browsecomp__browsecomp-0001"
    # The launcher guard must not reach the sandbox: it names the benchmark.
    assert config.environment.env == {}
    assert config.agent.network_mode == NetworkMode.PUBLIC
    assert config.verifier.network_mode == NetworkMode.PUBLIC
    assert config.verifier.environment_mode == VerifierEnvironmentMode.SEPARATE
    assert config.verifier.environment is not None
    assert config.verifier.environment.network_mode == NetworkMode.PUBLIC
    assert config.verifier.env == {"OPENAI_API_KEY": "${OPENAI_API_KEY}"}
    assert config.artifacts == ["/app/response.txt"]
    assert (task_dir / "tests/Dockerfile").is_file()
    assert '"openai>=2.0.0,<3"' in (task_dir / "tests/Dockerfile").read_text(
        encoding="utf-8"
    )

    generated_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in task_dir.rglob("*")
        if path.is_file() and path.suffix in {".json", ".md", ".py", ".sh", ".toml"}
    )
    assert "{official_query}" not in generated_text
    assert "{task_id}" not in generated_text
    assert "{problem_topic}" not in generated_text
    assert "{answer_b64}" not in generated_text


@pytest.mark.skipif(os.name == "nt", reason="executes the oracle bash script")
def test_oracle_solution_writes_official_response_format(tmp_path: Path) -> None:
    task_dir = _runtime_task(tmp_path)
    response_path = tmp_path / "response.txt"
    env = os.environ.copy()
    env["RESPONSE_PATH"] = str(response_path)

    result = subprocess.run(
        ["bash", str(task_dir / "solution/solve.sh")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert response_path.read_text(encoding="utf-8") == (
        "Explanation: This is the reference answer supplied by the benchmark oracle.\n"
        "Exact Answer: Synthetic answer 1\n"
        "Confidence: 100%\n"
    )


def test_task_filters_accept_canonical_ids_and_reject_missing_ids(
    tmp_path: Path,
) -> None:
    adapter = _adapter(
        tmp_path,
        task_ids=["openai/browsecomp__browsecomp-0002,browsecomp_004"],
    )
    assert [path.name for path in adapter.run()] == [
        "browsecomp-0002",
        "browsecomp-0004",
    ]

    with pytest.raises(ValueError, match="Unknown BrowseComp task IDs: 99"):
        _adapter(tmp_path / "missing", task_ids=["99"]).run()


def test_adapter_refuses_unpinned_dataset_by_default(tmp_path: Path) -> None:
    dataset_path = tmp_path / "browsecomp.csv"
    _write_synthetic_dataset(dataset_path)

    with pytest.raises(ValueError, match="dataset checksum mismatch"):
        BrowseCompAdapter(
            output_dir=tmp_path / "tasks",
            dataset_source=dataset_path,
        ).run()


def test_overwrite_controls_existing_tasks(tmp_path: Path) -> None:
    adapter = _adapter(tmp_path, limit=1)
    task_dir = adapter.run()[0]
    marker = task_dir / "marker"
    marker.write_text("keep", encoding="utf-8")

    adapter.run()
    assert marker.exists()

    _adapter(tmp_path, limit=1, overwrite=True).run()
    assert not marker.exists()

    # A legacy plaintext export must never sit beside publishable scaffolds.
    legacy = task_dir.with_name("browsecomp-0002")
    answer = legacy / "tests/ground_truth.json"
    answer.parent.mkdir(parents=True)
    answer.write_text("legacy private data", encoding="utf-8")
    (legacy / "task.toml").write_text(
        '[task]\nname = "openai/browsecomp__browsecomp-0002"\n[metadata]\n',
        encoding="utf-8",
    )
    for overwrite in (False, True):
        with pytest.raises(ValueError, match="registry scaffold"):
            _adapter(tmp_path, limit=1, overwrite=overwrite).run()
    assert answer.exists()

    _adapter(tmp_path, task_ids=["2"], overwrite=True).run()
    assert not answer.exists()


def test_grader_uses_official_sampler_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JUDGE_MODEL", "must-not-override-the-pinned-model")
    grader = _load_grader_module()
    captured: dict[str, Any] = {}

    class Completions:
        def create(self, **kwargs: Any) -> Any:
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(message=SimpleNamespace(content="correct: yes"))
                ]
            )

    client = SimpleNamespace(chat=SimpleNamespace(completions=Completions()))
    protocol = {
        "grader_template": GRADER_TEMPLATE,
        "grader_pattern": GRADER_PATTERN,
        "grader_model": "gpt-4.1-2025-04-14",
        "system_message": "You are a helpful assistant.",
        "temperature": 0.5,
        "max_tokens": 2048,
    }

    grade, raw_response = grader.grade_response(
        question="Synthetic question?",
        correct_answer="Synthetic answer",
        agent_response="Explanation: x\nExact Answer: Synthetic answer\nConfidence: 90%",
        protocol=protocol,
        client=client,
    )

    assert grade == "yes"
    assert raw_response == "correct: yes"
    assert captured["model"] == "gpt-4.1-2025-04-14"
    assert captured["temperature"] == 0.5
    assert captured["max_tokens"] == 2048
    assert captured["messages"][0] == {
        "role": "system",
        "content": "You are a helpful assistant.",
    }
    assert "[question]: Synthetic question?" in captured["messages"][1]["content"]
    assert "[correct_answer]: Synthetic answer" in captured["messages"][1]["content"]


def test_reference_agent_constants_match_pinned_protocol() -> None:
    assert reference_agent.SIMPLE_EVALS_SOURCE_REVISION == OFFICIAL_SOURCE_REVISION
    assert reference_agent.UPSTREAM_REFERENCE_MODEL == OFFICIAL_CANDIDATE_MODEL
    assert reference_agent.REFERENCE_SYSTEM_MESSAGE == OFFICIAL_SYSTEM_MESSAGE
    assert reference_agent.REFERENCE_TEMPERATURE == OFFICIAL_CANDIDATE_TEMPERATURE
    assert reference_agent.REFERENCE_MAX_TOKENS == OFFICIAL_CANDIDATE_MAX_TOKENS


def test_reference_agent_selects_model_compatible_chat_parameters() -> None:
    messages = [{"role": "user", "content": "exact"}]

    assert BrowseCompReferenceAgent._request_parameters(
        "gpt-4.1-2025-04-14", messages
    ) == {
        "model": "gpt-4.1-2025-04-14",
        "messages": messages,
        "temperature": 0.5,
        "max_tokens": 2048,
    }
    assert BrowseCompReferenceAgent._request_parameters("gpt-5.6", messages) == {
        "model": "gpt-5.6",
        "messages": messages,
        "temperature": 0.5,
        "max_completion_tokens": 2048,
        "reasoning_effort": "none",
    }


@pytest.mark.asyncio
async def test_reference_agent_makes_exactly_one_official_candidate_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {"calls": 0}
    response_text = "Explanation: café 東京  \nExact Answer: synthetic  "

    class Completions:
        def create(self, **kwargs: Any) -> Any:
            captured["calls"] += 1
            captured["request"] = kwargs
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(message=SimpleNamespace(content=response_text))
                ],
                model="gpt-5.6-sol",
                usage=SimpleNamespace(
                    prompt_tokens=123,
                    completion_tokens=45,
                    prompt_tokens_details=SimpleNamespace(cached_tokens=20),
                ),
            )

    class FakeOpenAI:
        def __init__(self, *, api_key: str) -> None:
            captured["api_key"] = api_key
            self.chat = SimpleNamespace(completions=Completions())

    monkeypatch.setattr(reference_agent, "OpenAI", FakeOpenAI)
    monkeypatch.setenv("OPENAI_API_KEY", "host-key-must-not-win")
    environment = SimpleNamespace(upload_file=AsyncMock())
    context = AgentContext()
    instruction = QUERY_TEMPLATE.format(Question="Synthetic question?")
    agent = BrowseCompReferenceAgent(
        logs_dir=tmp_path / "logs",
        model_name="openai/gpt-5.6",
        extra_env={"OPENAI_API_KEY": "agent-key"},
    )

    await agent.run(instruction, environment, context)

    assert captured["api_key"] == "agent-key"
    assert captured["calls"] == 1
    request = captured["request"]
    assert set(request) == {
        "model",
        "messages",
        "temperature",
        "max_completion_tokens",
        "reasoning_effort",
    }
    assert request == {
        "model": "gpt-5.6",
        "messages": [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": instruction},
        ],
        "temperature": 0.5,
        "max_completion_tokens": 2048,
        "reasoning_effort": "none",
    }
    environment.upload_file.assert_awaited_once()
    local_path, remote_path = environment.upload_file.await_args.args
    assert remote_path == "/app/response.txt"
    assert Path(local_path).read_text(encoding="utf-8") == response_text
    assert not Path(local_path).read_bytes().endswith(b"\n")
    assert context.n_input_tokens == 123
    assert context.n_output_tokens == 45
    assert context.n_cache_tokens == 20
    assert context.metadata == {
        "protocol": "openai-simple-evals-compatible-one-shot",
        "source_revision": OFFICIAL_SOURCE_REVISION,
        "api": "chat.completions",
        "requested_model": "gpt-5.6",
        "actual_model": "gpt-5.6-sol",
        "sampling_parameters": {
            "temperature": 0.5,
            "max_completion_tokens": 2048,
            "reasoning_effort": "none",
        },
        "upstream_reference_profile": {
            "model": "gpt-4.1-2025-04-14",
            "temperature": 0.5,
            "max_tokens": 2048,
        },
        "tools": [],
        "n_logical_samples": 1,
        "n_api_attempts": 1,
        "transport_retries": 0,
        "request_status": "ok",
    }


@pytest.mark.asyncio
async def test_reference_agent_retries_none_but_accepts_empty_string(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    responses = [
        SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=None))],
            usage=None,
        ),
        SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=""))],
            usage=SimpleNamespace(
                prompt_tokens=1,
                completion_tokens=0,
                prompt_tokens_details=None,
            ),
        ),
    ]

    class Completions:
        def create(self, **kwargs: Any) -> Any:
            return responses.pop(0)

    sleep = AsyncMock()
    monkeypatch.setattr(reference_agent.asyncio, "sleep", sleep)
    agent = BrowseCompReferenceAgent(
        logs_dir=tmp_path,
        model_name="gpt-5.6",
        extra_env={"OPENAI_API_KEY": "unused"},
    )

    response, usage, retries, actual_model, request_status = await agent._sample(
        SimpleNamespace(chat=SimpleNamespace(completions=Completions())),
        request_parameters={
            "model": "gpt-5.6",
            "messages": [{"role": "user", "content": "exact"}],
            "temperature": 0.5,
            "max_completion_tokens": 2048,
            "reasoning_effort": "none",
        },
    )

    assert response == ""
    assert usage.prompt_tokens == 1
    assert retries == 1
    assert actual_model is None
    assert request_status == "ok"
    sleep.assert_awaited_once_with(1)


@pytest.mark.asyncio
async def test_reference_agent_preserves_bad_request_sentinel(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeBadRequestError(Exception):
        pass

    class Completions:
        def create(self, **kwargs: Any) -> Any:
            raise FakeBadRequestError("bad request")

    sleep = AsyncMock()
    monkeypatch.setattr(reference_agent, "BadRequestError", FakeBadRequestError)
    monkeypatch.setattr(reference_agent.asyncio, "sleep", sleep)
    agent = BrowseCompReferenceAgent(
        logs_dir=tmp_path,
        model_name="gpt-5.6",
        extra_env={"OPENAI_API_KEY": "unused"},
    )

    response, usage, retries, actual_model, request_status = await agent._sample(
        SimpleNamespace(chat=SimpleNamespace(completions=Completions())),
        request_parameters={
            "model": "gpt-5.6",
            "messages": [{"role": "user", "content": "exact"}],
            "temperature": 0.5,
            "max_completion_tokens": 2048,
            "reasoning_effort": "none",
        },
    )

    assert response == "No response (bad request)."
    assert usage is None
    assert retries == 0
    assert actual_model is None
    assert request_status == "bad_request"
    sleep.assert_not_awaited()


@pytest.mark.asyncio
async def test_reference_agent_relaxes_refused_sampling_values_or_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeBadRequestError(Exception):
        def __init__(self, code: str, param: str) -> None:
            self.code, self.param = code, param

    # What gpt-6.2-sol returned live: reasoning cannot be disabled, and a
    # reasoning request only takes the default temperature.
    refusals = [
        ("unsupported_value", "reasoning_effort"),
        ("unsupported_value", "temperature"),
    ]
    requests: list[dict[str, Any]] = []

    class Completions:
        def create(self, **kwargs: Any) -> Any:
            requests.append(kwargs)
            if len(requests) <= len(refusals):
                raise FakeBadRequestError(*refusals[len(requests) - 1])
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="answer"))],
                model="gpt-6.2-sol",
                usage=None,
            )

    client = SimpleNamespace(chat=SimpleNamespace(completions=Completions()))
    monkeypatch.setattr(reference_agent, "BadRequestError", FakeBadRequestError)
    monkeypatch.setattr(reference_agent, "OpenAI", lambda *, api_key: client)
    context = AgentContext()
    agent = BrowseCompReferenceAgent(
        logs_dir=tmp_path / "logs",
        model_name="openai/gpt-6.2-sol",
        extra_env={"OPENAI_API_KEY": "unused"},
    )

    await agent.run("question", SimpleNamespace(upload_file=AsyncMock()), context)

    sampling = [
        {k: v for k, v in request.items() if k not in {"model", "messages"}}
        for request in requests
    ]
    assert sampling == [
        {"temperature": 0.5, "max_completion_tokens": 2048, "reasoning_effort": "none"},
        {"temperature": 0.5, "max_completion_tokens": 2048, "reasoning_effort": "low"},
        {"max_completion_tokens": 2048, "reasoning_effort": "low"},
    ]
    # A relaxed run must not be mistaken for the upstream protocol.
    assert context.metadata is not None
    assert context.metadata["protocol"].endswith("+relaxed-sampling")
    assert context.metadata["sampling_parameters"] == sampling[-1]
    assert context.metadata["n_api_attempts"] == len(requests) == 3
    assert context.metadata["sampling_adjustments"] == {
        "temperature": {"requested": 0.5, "sent": None},
        "reasoning_effort": {"requested": "none", "sent": "low"},
    }

    # A refusal with no known substitute is a configuration error. It must fail
    # the trial, never be scored as the upstream bad-request sentinel.
    refusals[:] = [("unsupported_parameter", "max_tokens")]
    requests.clear()
    with pytest.raises(FakeBadRequestError):
        await agent._sample(
            client,
            request_parameters={"model": "gpt-6-sol", "messages": [], "max_tokens": 1},
        )
    assert len(requests) == 1


def test_reference_agent_accepts_explicit_openai_models_only(tmp_path: Path) -> None:
    agent = BrowseCompReferenceAgent(
        logs_dir=tmp_path,
        model_name="anthropic/claude-opus",
        extra_env={"OPENAI_API_KEY": "unused"},
    )
    with pytest.raises(ValueError, match="only supports OpenAI candidate models"):
        agent._api_model()

    agent = BrowseCompReferenceAgent(
        logs_dir=tmp_path,
        model_name="openai/gpt-5.6",
        extra_env={"OPENAI_API_KEY": "unused"},
    )
    assert agent._api_model() == "gpt-5.6"

    agent = BrowseCompReferenceAgent(
        logs_dir=tmp_path,
        extra_env={"OPENAI_API_KEY": "unused"},
    )
    with pytest.raises(ValueError, match="requires an explicit"):
        agent._api_model()


def test_reference_agent_import_path_works_through_factory(tmp_path: Path) -> None:
    agent = AgentFactory.create_agent_from_config(
        TrialAgentConfig(
            import_path=("browsecomp.reference_agent:BrowseCompReferenceAgent"),
            model_name="openai/gpt-5.6",
            env={"OPENAI_API_KEY": "configured"},
        ),
        logs_dir=tmp_path,
    )

    assert isinstance(agent, BrowseCompReferenceAgent)
    assert agent.extra_env == {"OPENAI_API_KEY": "configured"}


def test_reference_and_agentic_configs_keep_protocols_separate() -> None:
    adapter_dir = ADAPTER_SRC.parent
    one_shot_config = JobConfig.model_validate(
        yaml.safe_load(
            (adapter_dir / "run_browsecomp_oneshot.yaml").read_text(encoding="utf-8")
        )
    )
    agentic_config = JobConfig.model_validate(
        yaml.safe_load(
            (adapter_dir / "run_browsecomp_agentic.yaml").read_text(encoding="utf-8")
        )
    )

    assert one_shot_config.n_attempts == 1
    assert one_shot_config.extra_instruction_paths == []
    assert one_shot_config.agents[0].import_path == (
        "browsecomp.reference_agent:BrowseCompReferenceAgent"
    )
    assert one_shot_config.agents[0].model_name == "openai/gpt-5.6"
    assert one_shot_config.agents[0].mcp_servers == []
    assert one_shot_config.datasets[0].task_names == ["browsecomp-0001"]
    assert agentic_config.agents[0].name == "codex"
    assert agentic_config.agents[0].model_name == "openai/gpt-5.6"
    assert one_shot_config.agents[0].model_name == agentic_config.agents[0].model_name
    assert agentic_config.agents[0].kwargs == {
        "web_search": "live",
        "reasoning_effort": "max",
    }
    assert agentic_config.environment.type is not None
    assert agentic_config.environment.type.value == "daytona"
    assert agentic_config.extra_instruction_paths == [
        Path("src/browsecomp/src/browsecomp/agentic_instruction.md")
    ]
    assert agentic_config.datasets[0].path == Path("datasets/browsecomp-parity")
    assert agentic_config.datasets[0].task_names is None


def test_agentic_instruction_is_appended_only_by_agentic_job(tmp_path: Path) -> None:
    task_dir = _runtime_task(tmp_path)
    expected_query = QUERY_TEMPLATE.format(Question="Synthetic question 1?")
    base_task = Task(task_dir)
    agentic_task = Task(
        task_dir,
        extra_instruction_paths=[ADAPTER_SRC / "browsecomp/agentic_instruction.md"],
    )

    assert base_task.instruction == expected_query
    assert agentic_task.instruction.startswith(expected_query + "\n\n")
    assert "`/app/response.txt`" in agentic_task.instruction
    assert agentic_task.instruction.rstrip().endswith(
        "Do not cheat by looking up this question itself in benchmark datasets, "
        "answer keys, or other published solutions or hints specific to this task."
    )
    # Naming the benchmark would hand the agent the search key for its answers.
    added = agentic_task.instruction.removeprefix(expected_query)
    assert "browsecomp" not in added.lower()


def test_contamination_audit_flags_known_sources_without_echoing_content(
    tmp_path: Path,
) -> None:
    (tmp_path / "clean.log").write_text("ordinary search result", encoding="utf-8")
    assert audit.audit_path(tmp_path) == ([], [])

    leaked = tmp_path / "trajectory.json"
    leaked.write_text(
        '{"url": "https://example.test/browse_comp_test_set.csv", '
        '"secret": "must-not-be-echoed"}',
        encoding="utf-8",
    )
    matches, skipped = audit.audit_path(tmp_path)

    assert matches == [
        {
            "path": "trajectory.json",
            "indicator": "browse_comp_test_set.csv",
            "occurrences": 1,
        }
    ]
    assert skipped == []
    assert "must-not-be-echoed" not in json.dumps(matches)


def test_contamination_audit_reports_incomplete_scans(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(audit, "MAX_TEXT_FILE_BYTES", 4)
    (tmp_path / "binary.log").write_bytes(b"a\x00b")
    (tmp_path / "large.log").write_bytes(b"large")

    matches, skipped = audit.audit_path(tmp_path)

    assert matches == []
    assert skipped == [
        {"path": "binary.log", "reason": "binary"},
        {
            "path": "large.log",
            "reason": "file-too-large",
            "size_bytes": 5,
        },
    ]

    monkeypatch.setattr(sys, "argv", ["browsecomp-audit", str(tmp_path)])
    assert audit.main() == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "inconclusive"
    assert payload["matches"] == []
    assert payload["skipped"] == skipped


def test_contamination_audit_prioritizes_matches_over_skipped_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(audit, "MAX_TEXT_FILE_BYTES", 64)
    (tmp_path / "large.log").write_bytes(b"x" * 65)
    (tmp_path / "trajectory.json").write_text(
        '{"url": "browse_comp_test_set.csv"}',
        encoding="utf-8",
    )

    monkeypatch.setattr(sys, "argv", ["browsecomp-audit", str(tmp_path)])
    assert audit.main() == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "suspected-contamination"
    assert payload["matches"][0]["path"] == "trajectory.json"
    assert payload["skipped"] == [
        {
            "path": "large.log",
            "reason": "file-too-large",
            "size_bytes": 65,
        }
    ]


def test_contamination_audit_distinguishes_invalid_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing_path = tmp_path / "missing"
    monkeypatch.setattr(sys, "argv", ["browsecomp-audit", str(missing_path)])

    assert audit.main() == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"Audit path is not a directory: {missing_path}\n"


def test_grader_scores_non_utf8_response_as_zero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    grader = _load_grader_module()
    ground_truth_path = tmp_path / "ground_truth.json"
    protocol_path = tmp_path / "official_protocol.json"
    response_path = tmp_path / "response.txt"
    reward_path = tmp_path / "reward.txt"
    judgment_path = tmp_path / "judgment.json"
    ground_truth_path.write_text("{}", encoding="utf-8")
    protocol_path.write_text("{}", encoding="utf-8")
    response_path.write_bytes(b"\xff")
    monkeypatch.setattr(grader, "GROUND_TRUTH_PATH", ground_truth_path)
    monkeypatch.setattr(grader, "PROTOCOL_PATH", protocol_path)
    monkeypatch.setattr(grader, "REWARD_PATH", reward_path)
    monkeypatch.setattr(grader, "JUDGMENT_PATH", judgment_path)
    monkeypatch.setenv("RESPONSE_PATH", str(response_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    assert grader.main() == 0
    assert reward_path.read_text(encoding="utf-8") == "0"
    assert json.loads(judgment_path.read_text(encoding="utf-8")) == {
        "reward": 0,
        "correct": "no",
        "reason": "response is not valid UTF-8",
    }


def test_grader_retries_none_content_with_official_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    grader = _load_grader_module()
    responses = [
        SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=None))]
        ),
        SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="correct: yes"))]
        ),
    ]

    class Completions:
        def create(self, **kwargs: Any) -> Any:
            return responses.pop(0)

    sleeps: list[int] = []
    monkeypatch.setattr(grader.time, "sleep", sleeps.append)
    grade, raw_response = grader.grade_response(
        question="Synthetic question?",
        correct_answer="Synthetic answer",
        agent_response="",
        protocol={
            "grader_template": GRADER_TEMPLATE,
            "grader_pattern": GRADER_PATTERN,
            "grader_model": "gpt-4.1-2025-04-14",
            "system_message": "You are a helpful assistant.",
            "temperature": 0.5,
            "max_tokens": 2048,
        },
        client=SimpleNamespace(chat=SimpleNamespace(completions=Completions())),
    )

    assert grade == "yes"
    assert raw_response == "correct: yes"
    assert sleeps == [1]


def test_grader_preserves_bad_request_sentinel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    grader = _load_grader_module()

    class FakeBadRequestError(Exception):
        pass

    class Completions:
        def create(self, **kwargs: Any) -> Any:
            raise FakeBadRequestError("bad request")

    monkeypatch.setattr(grader.openai, "BadRequestError", FakeBadRequestError)
    grade, raw_response = grader.grade_response(
        question="Synthetic question?",
        correct_answer="Synthetic answer",
        agent_response="response",
        protocol={
            "grader_template": GRADER_TEMPLATE,
            "grader_pattern": GRADER_PATTERN,
            "grader_model": "gpt-4.1-2025-04-14",
            "system_message": "You are a helpful assistant.",
            "temperature": 0.5,
            "max_tokens": 2048,
        },
        client=SimpleNamespace(chat=SimpleNamespace(completions=Completions())),
    )

    assert grade == "no"
    assert raw_response == "No response (bad request)."


def _pin_synthetic_dataset(
    csv_path: Path, monkeypatch: pytest.MonkeyPatch
) -> list[dict[str, str]]:
    from browsecomp import adapter as module

    encrypted = _write_synthetic_dataset(csv_path)
    monkeypatch.setattr(
        module,
        "OFFICIAL_DATASET_SHA256",
        hashlib.sha256(csv_path.read_bytes()).hexdigest(),
    )
    monkeypatch.setattr(module, "OFFICIAL_TASK_COUNT", len(encrypted))
    return encrypted


def test_scaffold_export_and_private_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from harbor.cli.config_sources import load_config_source

    csv_path = tmp_path / "synthetic.csv"
    encrypted = _pin_synthetic_dataset(csv_path, monkeypatch)
    public = tmp_path / "public"
    _, scaffold = BrowseCompAdapter(public, task_ids=["1", "2"]).run()
    exported = {
        p.relative_to(scaffold): p.read_bytes()
        for p in scaffold.rglob("*")
        if p.is_file()
    }
    for forbidden in (
        "Synthetic question",
        "Synthetic answer",
        encrypted[1]["answer"],
        encrypted[1]["canary"],
        base64.b64encode(b"Synthetic answer 2").decode(),
    ):
        assert all(forbidden.encode() not in body for body in exported.values())

    config = tmp_path / "profile.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "agents": [{"name": "terminus-2", "model_name": "test/model"}],
                "datasets": [
                    {
                        "path": str(public),
                        "task_names": ["browsecomp-0002"],
                        "n_tasks": 1,
                    }
                ],
                "extra_instructions": ["Save the response to a file."],
            }
        )
    )
    private_tasks = []

    def run_harbor(args, *, check):
        assert args[:3] == ["harbor", "run", "-c"]
        job = JobConfig.model_validate(load_config_source(args[3]))
        assert len(job.tasks) == 1 and not job.datasets
        assert job.agents[0].model_name == "test/model"
        assert job.extra_instructions == ["Save the response to a file."]
        assert job.tasks[0].source == public.name
        path = job.tasks[0].path
        assert path is not None
        private_tasks.append(path)
        assert Task(path).instruction == QUERY_TEMPLATE.format(
            Question="Synthetic question 2?"
        )
        instruction = Task(
            path,
            extra_instruction_paths=job.extra_instruction_paths,
            extra_instructions=job.extra_instructions,
        ).instruction
        assert instruction.count("/app/response.txt") == 1
        assert (
            json.loads((path / "tests/ground_truth.json").read_text())["correct_answer"]
            == "Synthetic answer 2"
        )
        assert not (path / "solution/reference_answer.txt").exists()
        # Only the verifier build context may hold the answer.
        for file in (path / "environment").rglob("*"):
            if file.is_file():
                assert b"Synthetic answer" not in file.read_bytes()
        return SimpleNamespace(returncode=23)

    monkeypatch.setattr(runtime.subprocess, "run", run_harbor)
    assert cli.main(["run", "-c", str(config), "--dataset-path", str(csv_path)]) == 23
    assert private_tasks and not private_tasks[0].exists()
    assert exported == {
        p.relative_to(scaffold): p.read_bytes()
        for p in scaffold.rglob("*")
        if p.is_file()
    }


@pytest.mark.parametrize(
    "profile, agentic",
    [
        ("run_browsecomp.yaml", False),
        ("run_browsecomp_oneshot.yaml", False),
        ("run_browsecomp_agentic.yaml", True),
        ("run_browsecomp_search_pilot.yaml", True),
        ("legacy", True),
        ("plain", True),
        ("inline", True),
    ],
)
def test_launcher_preserves_configured_prompts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, profile: str, agentic: bool
) -> None:
    root = ADAPTER_SRC.parent
    csv_path = tmp_path / "synthetic.csv"
    _pin_synthetic_dataset(csv_path, monkeypatch)
    scaffold = BrowseCompAdapter(tmp_path / "public", limit=1).run()[0]
    suffix = (ADAPTER_SRC / "browsecomp/agentic_instruction.md").read_text()
    if profile.endswith(".yaml"):
        monkeypatch.chdir(root.parents[1])
        config = yaml.safe_load((root / profile).read_text())
    else:
        monkeypatch.chdir(tmp_path)
        config = {"agents": [{"name": "codex"}]}
        if profile == "legacy":
            config["extra_instruction_paths"] = [
                "src/browsecomp/agentic_instruction.md"
            ]
        elif profile == "inline":
            suffix = "Write the answer to /app/response.txt."
            config["extra_instructions"] = [suffix]
    config.update(datasets=[], tasks=[{"path": str(scaffold)}])
    job_path = tmp_path / "job.json"
    job_path.write_text(json.dumps(config))
    expected = QUERY_TEMPLATE.format(Question="Synthetic question 1?")
    if agentic:
        expected += "\n\n" + suffix

    def run_harbor(args, *, check):
        job = JobConfig.model_validate_json(Path(args[3]).read_text())
        task = Task(
            job.tasks[0].path,
            extra_instruction_paths=job.extra_instruction_paths,
            extra_instructions=job.extra_instructions,
        )
        assert task.instruction == expected
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(runtime.subprocess, "run", run_harbor)
    assert cli.main(["run", "-c", str(job_path), "--dataset-path", str(csv_path)]) == 0


def test_launcher_rejects_shared_one_shot_and_agentic_prompt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "mixed.json"
    config.write_text(
        json.dumps(
            {
                "agents": [
                    {"name": "browsecomp.reference_agent:BrowseCompReferenceAgent"},
                    {"name": "codex"},
                ]
            }
        )
    )
    with pytest.raises(SystemExit) as exc:
        cli.main(["run", "-c", str(config)])
    assert exc.value.code == 2
    assert "separate jobs" in capsys.readouterr().err


def test_search_pilot_plan_matches_harbor_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = ADAPTER_SRC.parent
    cfg = JobConfig.model_validate(
        yaml.safe_load((root / "run_browsecomp_search_pilot.yaml").read_text())
    )
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    plan = json.loads(
        subprocess.check_output(
            [sys.executable, str(root / "search_reference.py"), "--plan"],
            text=True,
        )
    )
    adapter = BrowseCompAdapter(Path("."), examples=30)
    expected = [f"browsecomp-{i:04d}" for i in adapter.select_indices(1266)]
    assert plan["task_ids"] == cfg.datasets[0].task_names == expected
    assert plan["agent"]["model_name"] == cfg.agents[0].model_name
    assert cfg.agents[0].kwargs["web_search"] == "live"
    assert cfg.agents[0].override_timeout_sec == 3600
    assert cfg.extra_instruction_paths == [
        Path("src/browsecomp/src/browsecomp/agentic_instruction.md")
    ]
