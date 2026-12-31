"""Offline controls for the emitted BrowseComp verifier; no model calls."""

import base64
import errno
import hashlib
import importlib.util
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
import requests

TEMPLATE = Path(__file__).parents[2] / "src/browsecomp/task-template/tests"


def judge_reply(verdict="yes"):
    return (
        "extracted_final_answer: Synthetic answer\n\n"
        "reasoning: The answers match.\n\n"
        f"correct: {verdict}\n\nconfidence: 100"
    )


@pytest.fixture
def grader(monkeypatch):
    # Prevent a developer's credentials or mode from changing synthetic controls.
    for name in (
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "JUDGE_MODEL",
        "BROWSECOMP_GRADER_MODE",
    ):
        monkeypatch.delenv(name, raising=False)

    def unexpected_request(*args, **kwargs):
        pytest.fail("offline verifier test attempted a real model call")

    monkeypatch.setattr(requests, "post", unexpected_request)
    spec = importlib.util.spec_from_file_location(
        "browsecomp_grader", TEMPLATE / "test_outputs.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot import synthetic verifier fixture")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("verdict,expected", [("yes", True), ("no", False)])
def test_structured_verdict(grader, verdict, expected):
    assert grader.parse_verdict(judge_reply(verdict)) is expected


@pytest.mark.parametrize(
    "reply",
    [
        "incorrect: yes",
        "correct: yes or correct: no",
        "correct: maybe",
        "correct: yes, definitely",
        "correct: yes\ncorrect: no",
        "correct: yes\ncorrect: yes",
        "reasoning: The phrase correct: yes is not a verdict.",
        "",
        "Error: unavailable",
        "correct: yes\ncorrect: maybe",
    ],
)
def test_malformed_reply_is_not_a_benchmark_outcome(grader, reply):
    with pytest.raises(grader.JudgeError):
        grader._grade_with_llm(
            lambda messages: reply,
            "Synthetic question",
            "expected",
            "wrong",
        )


def test_reasoning_cannot_override_anchored_verdict(grader):
    reply = (
        "extracted_final_answer: wrong\n"
        "reasoning: The candidate quoted incorrect: yes and correct: yes.\n"
        "correct: no\nconfidence: 0"
    )
    assert grader.parse_verdict(reply) is False


def test_grade_with_llm_uses_official_template(grader):
    messages = []

    def sampler(received):
        messages.extend(received)
        return judge_reply("no")

    assert (
        grader._grade_with_llm(sampler, "Synthetic question", "expected", "wrong")
        is False
    )
    assert messages == [
        {
            "role": "user",
            "content": grader.GRADER_TEMPLATE.format(
                question="Synthetic question",
                correct_answer="expected",
                response="wrong",
            ),
        }
    ]
    for criterion in (
        "extracted_final_answer:",
        "reasoning:",
        "within a small margin of error for numerical problems",
        "any inconsistency, ambiguity, non-equivalency",
        "do not argue for any answer different than [correct_answer]",
        "confidence:",
    ):
        assert criterion in grader.GRADER_TEMPLATE


@pytest.fixture
def synthetic_answer(grader, monkeypatch, tmp_path):
    answer = tmp_path / "answer.txt"
    answer.write_text("Synthetic Answer\n", encoding="utf-8")
    monkeypatch.setattr(grader, "ANSWER_FILE", str(answer))
    monkeypatch.setattr(
        grader,
        "EXPECTED_ANSWER_B64",
        base64.b64encode(b"synthetic answer").decode(),
    )
    monkeypatch.setattr(grader, "QUESTION", "Synthetic question")
    return answer


def test_default_mode_requires_judge_even_for_exact_answer(grader, synthetic_answer):
    with pytest.raises(grader.JudgeError):
        grader.grade_answer()


@pytest.mark.parametrize(
    "submission,expected", [("synthetic answer", True), ("wrong", False)]
)
def test_explicit_strict_mode_has_no_model_calls(
    grader, synthetic_answer, monkeypatch, submission, expected
):
    synthetic_answer.write_text(submission, encoding="utf-8")
    monkeypatch.setenv("BROWSECOMP_GRADER_MODE", "strict")

    def unexpected_request(*args, **kwargs):
        pytest.fail("strict plumbing mode attempted a model call")

    monkeypatch.setattr(requests, "post", unexpected_request)
    assert grader.grade_answer() is expected


def test_unknown_mode_is_error(grader, synthetic_answer, monkeypatch):
    monkeypatch.setenv("BROWSECOMP_GRADER_MODE", "fallback")
    with pytest.raises(grader.JudgeError):
        grader.grade_answer()


@pytest.mark.parametrize("correct,exit_code", [(True, 0), (False, 10)])
def test_main_outcome_exit_codes(grader, monkeypatch, correct, exit_code):
    monkeypatch.setattr(grader, "grade_answer", lambda: correct)
    assert grader.main() == exit_code


def test_main_judge_error_has_distinct_exit(grader, monkeypatch):
    def fail():
        raise grader.JudgeError("Synthetic judge failure")

    monkeypatch.setattr(grader, "grade_answer", fail)
    assert grader.main() == 2


@pytest.mark.parametrize(
    "python_exit,expected_reward",
    [(0, "1"), (10, "0"), (1, None), (2, None), (137, None)],
)
def test_shell_only_writes_rewards_for_completed_outcomes(
    tmp_path, python_exit, expected_reward
):
    # Use the production control flow, redirecting only its fixed output directory.
    logs = tmp_path / "logs"
    logs.mkdir()
    stale_reward = logs / "reward.txt"
    stale_reward.write_text("1\n", encoding="utf-8")
    stale_json = logs / "reward.json"
    stale_json.write_text('{"reward": 1}\n', encoding="utf-8")
    script = tmp_path / "test.sh"
    script.write_text(
        (TEMPLATE / "test.sh")
        .read_text(encoding="utf-8")
        .replace("/logs/verifier", str(logs)),
        encoding="utf-8",
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    python = bin_dir / "python3"
    python.write_text(f"#!/bin/sh\nexit {python_exit}\n", encoding="utf-8")
    python.chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    result = subprocess.run(
        ["bash", str(script)], env=env, capture_output=True, text=True, check=False
    )
    assert not stale_json.exists()
    if expected_reward is None:
        assert result.returncode != 0
        assert not stale_reward.exists()
    else:
        assert result.returncode == 0
        assert stale_reward.read_text(encoding="utf-8").strip() == expected_reward


@pytest.mark.parametrize(
    "reply",
    [
        "correct: yes",
        "```\n" + judge_reply() + "\n```",
        judge_reply().replace("confidence: 100", "confidence: 101"),
        judge_reply().replace("confidence: 100", "confidence: unknown"),
        judge_reply().replace("confidence: 100", ""),
        judge_reply().replace(
            "extracted_final_answer: Synthetic answer", "extracted_final_answer:"
        ),
        judge_reply().replace("reasoning: The answers match.", "reasoning:"),
        judge_reply() + "\nconfidence: 10",
        judge_reply().replace("correct: yes", "correct: YES"),
        judge_reply().replace("correct: yes", "Correct: yes"),
        "reasoning: Same\nextracted_final_answer: x\ncorrect: yes\nconfidence: 100",
    ],
)
def test_incomplete_or_invalid_structured_reply_is_error(grader, reply):
    with pytest.raises(grader.JudgeError):
        grader.parse_verdict(reply)


@pytest.mark.parametrize("confidence", ["0", "100", "75%", "37.5%"])
def test_confidence_boundaries(grader, confidence):
    assert (
        grader.parse_verdict(
            judge_reply().replace("confidence: 100", f"confidence: {confidence}")
        )
        is True
    )


class SyntheticResponse:
    def __init__(self, content, finish_reason="stop"):
        self.content = content
        self.finish_reason = finish_reason

    def raise_for_status(self):
        return None

    def json(self):
        return {
            "choices": [
                {
                    "message": {"content": self.content},
                    "finish_reason": self.finish_reason,
                }
            ]
        }


def test_sampler_uses_pinned_official_judge(grader, monkeypatch):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return SyntheticResponse(judge_reply())

    monkeypatch.setattr(requests, "post", post)
    sampler = grader.LLMSampler("synthetic-key", "https://judge.invalid/v1")
    message = {"role": "user", "content": "synthetic prompt"}
    assert sampler([message]) == judge_reply()
    assert len(calls) == 1
    url, arguments = calls[0]
    assert url == "https://judge.invalid/v1/chat/completions"
    assert arguments["json"] == {
        "model": "gpt-4.1-2025-04-14",
        "messages": [
            {"role": "system", "content": "You are a helpful assistant."},
            message,
        ],
        "temperature": 0.5,
        "max_tokens": 2048,
    }
    assert arguments["timeout"] == 60


@pytest.mark.parametrize(
    "failure",
    [
        "transport",
        "http",
        "json",
        "truncated",
        "filtered",
        "missing_choices",
        "empty_content",
    ],
)
def test_sampler_errors_never_become_wrong_answers(grader, monkeypatch, failure):
    calls = []

    class FailedResponse(SyntheticResponse):
        def raise_for_status(self):
            if failure == "http":
                raise requests.HTTPError("synthetic HTTP failure")

        def json(self):
            if failure == "json":
                raise ValueError("synthetic malformed JSON")
            if failure == "missing_choices":
                return {"error": "synthetic"}
            return super().json()

    def post(*args, **kwargs):
        calls.append(1)
        if failure == "transport":
            raise requests.Timeout("synthetic timeout")
        finish_reason = {"truncated": "length", "filtered": "content_filter"}.get(
            failure, "stop"
        )
        content = "" if failure == "empty_content" else judge_reply()
        return FailedResponse(content, finish_reason)

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(grader.time, "sleep", lambda duration: None)
    with pytest.raises(grader.JudgeError):
        grader.LLMSampler("synthetic-key", "https://judge.invalid/v1")([])
    assert 1 <= len(calls) <= 3


def test_llm_mode_does_not_shortcut_exact_match(grader, synthetic_answer, monkeypatch):
    calls = []
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")

    def post(*args, **kwargs):
        calls.append(1)
        return SyntheticResponse(judge_reply("no"))

    monkeypatch.setattr(requests, "post", post)
    assert grader.grade_answer() is False
    assert calls == [1]


@pytest.mark.parametrize("missing", [True, False])
def test_missing_or_empty_submission_is_genuine_incorrect(
    grader, synthetic_answer, monkeypatch, missing
):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")
    if missing:
        synthetic_answer.unlink()
    else:
        synthetic_answer.write_text(" \n", encoding="utf-8")

    def unexpected_request(*args, **kwargs):
        pytest.fail("empty submission attempted a model call")

    monkeypatch.setattr(requests, "post", unexpected_request)
    assert grader.grade_answer() is False


@pytest.mark.parametrize("verdict", ["yes", "no"])
def test_verdict_must_be_on_its_own_field_line(grader, verdict):
    reply = judge_reply(verdict).replace(f"correct: {verdict}", f"correct:\n{verdict}")
    with pytest.raises(grader.JudgeError):
        grader.parse_verdict(reply)


def test_unexpected_local_failure_is_error_not_outcome(grader, monkeypatch, capsys):
    def fail():
        raise OSError("synthetic sensitive content")

    monkeypatch.setattr(grader, "grade_answer", fail)
    assert grader.main() == 2
    captured = capsys.readouterr()
    assert "synthetic sensitive content" not in captured.err


def test_official_template_matches_pinned_upstream_bytes(grader):
    # AST-evaluated GRADER_TEMPLATE at OpenAI simple-evals@652c89d0ca9df547706735883097e9537d40dc47;
    # source Git blob 4485e8fb84fa7a28eba91c9131a4e534fd7c77fb.
    assert hashlib.sha256(grader.GRADER_TEMPLATE.encode()).hexdigest() == (
        "0f0023ee579b8c134f1834ed8952778b9e01460e31d47c242ee3629da9d44835"
    )


def test_mixed_case_duplicate_verdict_is_error(grader):
    reply = judge_reply().replace("correct: yes", "correct: yes\nCorrect: no")
    with pytest.raises(grader.JudgeError):
        grader.parse_verdict(reply)


def test_explicit_refusal_is_error_even_with_verdict_content(grader, monkeypatch):
    class RefusalResponse(SyntheticResponse):
        def json(self):
            value = super().json()
            value["choices"][0]["message"]["refusal"] = "Synthetic refusal"
            return value

    monkeypatch.setattr(
        requests, "post", lambda *args, **kwargs: RefusalResponse(judge_reply())
    )
    with pytest.raises(grader.JudgeError):
        grader.LLMSampler("synthetic-key")([])


def test_unmatched_judge_model_cannot_be_silently_selected(grader, monkeypatch):
    monkeypatch.setenv("JUDGE_MODEL", "gpt-4o")
    with pytest.raises(grader.JudgeError):
        grader.LLMSampler("synthetic-key")


@pytest.mark.parametrize("mode", ["strict", "llm"])
@pytest.mark.parametrize("invalid_kind", ["directory", "invalid_utf8"])
def test_agent_created_invalid_submission_is_incorrect(
    grader, synthetic_answer, monkeypatch, mode, invalid_kind
):
    monkeypatch.setenv("BROWSECOMP_GRADER_MODE", mode)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")
    if invalid_kind == "directory":
        synthetic_answer.unlink()
        synthetic_answer.mkdir()
    else:
        synthetic_answer.write_bytes(b"\xff")
    assert grader.main() == 10


@pytest.mark.parametrize("mode", ["strict", "llm"])
@pytest.mark.parametrize("operation", ["stat", "read_text"])
@pytest.mark.parametrize("error_type", [PermissionError, OSError])
def test_real_submission_io_failure_remains_verifier_error(
    grader, synthetic_answer, monkeypatch, capsys, mode, operation, error_type
):
    monkeypatch.setenv("BROWSECOMP_GRADER_MODE", mode)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")
    original = getattr(Path, operation)

    def fail_on_answer(path, *args, **kwargs):
        if path == synthetic_answer:
            raise error_type(
                errno.EACCES if error_type is PermissionError else errno.EIO,
                "synthetic private I/O detail",
            )
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, operation, fail_on_answer)
    assert grader.main() == 2
    assert "synthetic private I/O detail" not in capsys.readouterr().err


@pytest.mark.parametrize(
    "invalid_kind",
    [
        "directory",
        "invalid_utf8",
        pytest.param(
            "fifo",
            marks=pytest.mark.skipif(
                not hasattr(os, "mkfifo"), reason="FIFO requires POSIX"
            ),
        ),
    ],
)
def test_production_shell_scores_invalid_submission_with_real_python(
    tmp_path, invalid_kind
):
    answer = tmp_path / "answer.txt"
    if invalid_kind == "directory":
        answer.mkdir()
    elif invalid_kind == "fifo":
        os.mkfifo(answer)
    else:
        answer.write_bytes(b"\xff")
    grader_path = tmp_path / "test_outputs.py"
    grader_path.write_text(
        (TEMPLATE / "test_outputs.py")
        .read_text(encoding="utf-8")
        .replace("__ANSWER_B64__", base64.b64encode(b"synthetic answer").decode())
        .replace("__QUESTION_LITERAL__", "Synthetic question"),
        encoding="utf-8",
    )
    logs = tmp_path / "logs"
    script = tmp_path / "test.sh"
    script.write_text(
        (TEMPLATE / "test.sh")
        .read_text(encoding="utf-8")
        .replace("/logs/verifier", shlex.quote(str(logs)))
        .replace("/tests/test_outputs.py", shlex.quote(str(grader_path)))
        .replace("python3 ", shlex.quote(sys.executable) + " "),
        encoding="utf-8",
    )
    # Explicit strict mode requires no credentials or network calls in the child.
    env = {
        "PATH": os.defpath,
        "ANSWER_FILE": str(answer),
        "BROWSECOMP_GRADER_MODE": "strict",
        "PYTHONNOUSERSITE": "1",
    }
    result = subprocess.run(
        ["bash", str(script)],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (logs / "reward.txt").read_text(encoding="utf-8").strip() == "0"
