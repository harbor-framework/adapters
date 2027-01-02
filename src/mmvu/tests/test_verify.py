"""Verifier outcomes, using a local HTTP server that speaks the OpenAI API."""

from __future__ import annotations

import http.server
import json
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import EVAL_UTILS

from mmvu.catalog import JUDGE_NAMES, _select_definitions
from mmvu.runtime import mmvu_verify

MC = {
    "id": "validation_1",
    "question_type": "multiple-choice",
    "question": "Which?",
    "choices": {"A": "one", "B": "two", "C": "three", "D": "four", "E": "five"},
    "answer": "C",
}
OPEN = {
    **MC,
    "id": "validation_0",
    "question_type": "open-ended",
    "answer": "Dolly Zoom",
}


class Judge:
    """Scripted judge replies and the requests that asked for them."""

    def __init__(self) -> None:
        self.replies: list[Any] = []
        self.requests: list[dict[str, Any]] = []
        self.sleeps: list[float] = []


def completion(message: dict[str, Any], finish_reason: str = "stop") -> dict[str, Any]:
    return {
        "id": "synthetic",
        "object": "chat.completion",
        "created": 0,
        "model": "synthetic",
        "choices": [{"index": 0, "finish_reason": finish_reason, "message": message}],
    }


def verdict(correct: bool, answer: str = "C") -> dict[str, Any]:
    content = json.dumps({"extracted_answer": answer, "correct": correct})
    return completion({"role": "assistant", "content": content})


@pytest.fixture
def judge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Judge]:
    state = Judge()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            state.requests.append({"path": self.path, **json.loads(body)})
            reply = state.replies.pop(0) if len(state.replies) > 1 else state.replies[0]
            if reply == "timeout":
                threading.Event().wait(0.4)
                return
            status = reply if isinstance(reply, int) else 200
            payload = {"error": {"message": "synthetic"}} if status != 200 else reply
            if reply == "quota":
                status = 429
                payload = {
                    "error": {
                        "code": "insufficient_quota",
                        "message": "quota exhausted",
                    }
                }
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: object) -> None:
            pass

    module = _select_definitions(EVAL_UTILS, JUDGE_NAMES, "synthetic")
    (tmp_path / "upstream_judge.py").write_text(
        "from pydantic import BaseModel\n" + module, encoding="utf-8"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    sys.modules.pop("upstream_judge", None)
    monkeypatch.setattr(mmvu_verify, "REQUEST_TIMEOUT_SEC", 0.2)
    monkeypatch.setattr(mmvu_verify.time, "sleep", state.sleeps.append)
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        monkeypatch.setenv("MMVU_JUDGE_MODE", "openai")
        monkeypatch.setenv("MMVU_JUDGE_API_KEY", "synthetic")
        monkeypatch.setenv(
            "MMVU_JUDGE_BASE_URL", f"http://127.0.0.1:{httpd.server_port}/v1"
        )
        yield state
        httpd.shutdown()
    sys.modules.pop("upstream_judge", None)


def run(tmp_path: Path, record: dict, response: str | bytes | None) -> tuple[int, dict]:
    path = tmp_path / "response.txt"
    if response is not None:
        path.write_bytes(response.encode() if isinstance(response, str) else response)
    logs = tmp_path / "logs"
    code = mmvu_verify.verify(record, path, logs)
    files = {p.name: json.loads(p.read_text("utf-8")) for p in logs.iterdir()}
    return code, files


@pytest.mark.parametrize("correct", [True, False])
def test_judge_verdict_becomes_the_reward(judge: Judge, tmp_path: Path, correct: bool):
    judge.replies = [verdict(correct)]
    code, files = run(tmp_path, MC, "It is C")
    assert code == 0
    assert files["reward.json"] == {
        "reward": float(correct),
        "judge_is_mock": 0.0,
        "no_submission": 0.0,
    }
    result = files["judge_result.json"]
    assert result["status"] == ("correct" if correct else "incorrect")
    assert result["judge"] == "gpt-5.4-mini-2026-03-17"


@pytest.mark.parametrize(
    ("failure", "kind"),
    [
        (
            completion({"role": "assistant", "content": None, "refusal": "no"}),
            "refused",
        ),
        (completion({"role": "assistant", "content": '{"extr'}, "length"), "truncated"),
    ],
)
def test_response_specific_error(judge: Judge, tmp_path: Path, failure: Any, kind: str):
    judge.replies = [failure]
    code, files = run(tmp_path, MC, "A")
    assert code == 1 and len(judge.requests) == (2 if kind == "truncated" else 1)
    assert "reward.json" not in files
    assert files["infrastructure_error.json"]["kind"] == kind


def test_request_has_the_upstream_parameters(judge: Judge, tmp_path: Path):
    judge.replies = [verdict(True)]
    run(tmp_path, OPEN, "dolly zoom")
    (request,) = judge.requests
    assert request["path"] == "/v1/chat/completions"
    assert request["model"] == "gpt-5.4-mini-2026-03-17"
    assert (request["temperature"], request["top_p"]) == (1.0, 1.0)
    assert request["max_completion_tokens"] == 128
    assert request["messages"] == [
        {"role": "system", "content": "Judge. Concept."},
        {"role": "user", "content": "Dolly Zoom|dolly zoom"},
    ]
    schema = request["response_format"]["json_schema"]
    assert schema["name"] == "EvaluationOutput" and schema["strict"] is True


@pytest.mark.parametrize("response", [None, "", " \n\t"])
def test_missing_answer_scores_zero_without_a_judge_call(
    judge: Judge, tmp_path: Path, response: str | None
):
    code, files = run(tmp_path, MC, response)
    assert code == 0
    assert files["reward.json"]["reward"] == 0.0
    assert files["reward.json"]["no_submission"] == 1.0
    assert files["judge_result.json"]["status"] == (
        "missing_submission" if response is None else "empty_submission"
    )
    assert judge.requests == []


def test_unusable_submissions(judge: Judge, tmp_path: Path):
    oversized = b"x" * (mmvu_verify.MAX_RESPONSE_BYTES + 1)
    _, files = run(tmp_path, MC, oversized)
    assert files["judge_result.json"]["status"] == "invalid_submission"
    (tmp_path / "response.txt").unlink()
    (tmp_path / "secret").write_text("C")
    (tmp_path / "response.txt").symlink_to(tmp_path / "secret")
    _, files = run(tmp_path, MC, None)
    assert files["judge_result.json"]["status"] == "missing_submission"
    assert judge.requests == []


INVALID = [
    completion({"role": "assistant", "content": "not json"}),
    completion({"role": "assistant", "content": '{"correct": "maybe"}'}),
    {**completion({}), "choices": []},
]


@pytest.mark.parametrize("failure", [429, 500, "timeout", *INVALID])
def test_transient_failure_is_retried(judge: Judge, tmp_path: Path, failure: Any):
    judge.replies = [failure, failure, verdict(True)]
    code, files = run(tmp_path, MC, "C")
    assert code == 0 and files["reward.json"]["reward"] == 1.0
    assert len(judge.requests) == 3
    low, high = (10, 20) if failure == 429 else (5, 10)
    assert len(judge.sleeps) == 2
    assert all(low <= delay <= high for delay in judge.sleeps)


@pytest.mark.parametrize("failure", [429, 500, "timeout", INVALID[0], INVALID[2]])
def test_exhausted_judge_is_an_error_not_a_wrong_answer(
    judge: Judge, tmp_path: Path, failure: Any
):
    judge.replies = [failure]
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "reward.json").write_text('{"reward": 1.0}')  # left by an earlier run
    code, files = run(tmp_path, MC, "C")
    assert code == 1
    assert set(files) == {"infrastructure_error.json"}
    assert "after 10 attempts" in files["infrastructure_error.json"]["error"]
    assert len(judge.requests) == mmvu_verify.ATTEMPTS


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422, "quota"])
def test_permanent_failure_is_not_retried(
    judge: Judge, tmp_path: Path, status: int | str
):
    judge.replies = [status]
    code, files = run(tmp_path, MC, "C")
    assert code == 1 and "reward.json" not in files
    assert len(judge.requests) == 1


def test_missing_key_and_unknown_mode_are_errors(
    judge: Judge, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("MMVU_JUDGE_MODE", raising=False)
    monkeypatch.setenv("MMVU_JUDGE_API_KEY", "")
    assert run(tmp_path, MC, "C")[0] == 1
    monkeypatch.setenv("MMVU_JUDGE_MODE", "other")
    assert run(tmp_path, MC, "C")[0] == 1
    assert judge.requests == []


@pytest.mark.parametrize(
    ("record", "response", "correct"),
    [
        (MC, "Therefore, the final answer is: C", True),
        (MC, "The final answer is A. No, the final answer is: $C.", True),
        (MC, "(C) three", True),
        (MC, "Therefore, the final answer is: B", False),
        (MC, "Considering everything, I cannot say", False),
        (OPEN, "Therefore, the final answer is: 'Answer: dolly  zoom'", True),
        (OPEN, "Dolly Zoom", True),
        (OPEN, "Therefore, the final answer is: pan", False),
    ],
)
def test_mock_judge_is_offline_and_labelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record: dict, response, correct
):
    monkeypatch.setenv("MMVU_JUDGE_MODE", "mock")
    code, files = run(tmp_path, record, response)
    assert code == 0
    assert files["reward.json"]["reward"] == float(correct)
    assert files["reward.json"]["judge_is_mock"] == 1.0
    assert files["judge_result.json"]["judge"] == "mock"


def test_truncated_then_valid(judge: Judge, tmp_path: Path):
    judge.replies = [
        completion({"role": "assistant", "content": "{"}, "length"),
        verdict(True),
    ]
    code, files = run(tmp_path, MC, "C")
    assert code == 0 and files["reward.json"]["reward"] == 1
    assert len(judge.requests) == 2


def test_terminal_scoring_is_opt_in(judge: Judge, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MMVU_TERMINAL_AS_ZERO", "1")
    judge.replies = [
        completion({"role": "assistant", "content": None, "refusal": "declined"})
    ]
    code, files = run(tmp_path, MC, "A")
    assert code == 0 and files["reward.json"]["reward"] == 0
    assert files["judge_result.json"]["status"] == "refused"
    judge.replies = [401]
    code, files = run(tmp_path, MC, "A")
    assert code == 1 and files["infrastructure_error.json"]["kind"] == "configuration"
