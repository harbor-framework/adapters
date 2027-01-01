"""Score one MMVU response in the isolated verifier.

Outcomes are kept apart on purpose:

* no response, or an unusable one: reward 0, judge not called;
* response judged correct or incorrect: reward 1 or 0;
* the judge failed: no reward file and exit code 1, so Harbor reports an error.
  Upstream counts this case as a wrong answer.

``MMVU_JUDGE_MODE=mock`` is an offline check of the pipeline. It is marked in
every result and must never be reported as an MMVU score.
"""

from __future__ import annotations

import json
import os
import random
import re
import sys
import time
from pathlib import Path
from typing import Any

import openai

# The request parameters of the upstream ``get_acc_async``.
DEFAULT_JUDGE_MODEL = "gpt-5.4-mini-2026-03-17"
JUDGE_PARAMETERS: dict[str, Any] = {
    "temperature": 1.0,
    "max_completion_tokens": 128,
    "top_p": 1.0,
}
ATTEMPTS = 10
REQUEST_TIMEOUT_SEC = 45.0
MAX_RESPONSE_BYTES = 100_000


class JudgeError(RuntimeError):
    """The judge gave no usable verdict. This says nothing about the answer."""


class VerdictError(JudgeError):
    """A response-specific failure that should not be retried as an outage."""


def read_response(path: Path) -> tuple[str | None, str]:
    """Return the response, or ``None`` and the reason it cannot be judged."""
    if path.is_symlink() or not path.is_file():
        return None, "no_submission"
    data = path.read_bytes()
    if len(data) > MAX_RESPONSE_BYTES:
        return None, "invalid_submission"
    text = data.decode("utf-8", errors="replace")
    return (text, "") if text.strip() else (None, "no_submission")


def _final_answer(response: str) -> str:
    """Return what follows the last 'final answer is' marker, if there is one."""
    tail = re.split(r"final answer is\s*:?", response, flags=re.IGNORECASE)[-1]
    tail = re.sub(r"^[\s'\"*]*answer\s*:", "", tail, flags=re.IGNORECASE)
    return tail.strip().strip("'\"*$. \n")


def mock_judge(record: dict[str, Any], response: str) -> dict[str, Any]:
    """Compare literally. This is a pipeline check, not a scoring rule."""
    answer = _final_answer(response)
    if record["question_type"] == "multiple-choice":
        match = re.match(r"\(?([A-E])(?![A-Za-z])", answer)
        extracted = match.group(1) if match else ""
        return {"extracted_answer": extracted, "correct": extracted == record["answer"]}

    def normalize(text: str) -> str:
        return " ".join(text.split()).casefold().strip("'\"*$. ")

    correct = normalize(answer) == normalize(record["answer"])
    return {"extracted_answer": answer, "correct": correct}


def openai_judge(
    client: Any,
    model: str,
    messages: list[dict[str, str]],
    output_format: type,
) -> dict[str, Any]:
    """Send the upstream request with the upstream number of attempts."""
    error = ""
    for attempt in range(ATTEMPTS):
        if attempt:
            limited = error.startswith("RateLimitError")
            time.sleep(random.uniform(10, 20) if limited else random.uniform(5, 10))
        try:
            completion = client.beta.chat.completions.parse(
                model=model,
                messages=messages,
                response_format=output_format,
                **JUDGE_PARAMETERS,
            )
        except openai.LengthFinishReasonError as exc:
            raise VerdictError("truncated") from exc
        except openai.ContentFilterFinishReasonError as exc:
            raise VerdictError("refused") from exc
        except (
            openai.BadRequestError,
            openai.AuthenticationError,
            openai.PermissionDeniedError,
            openai.NotFoundError,
        ) as exc:
            raise JudgeError(f"{type(exc).__name__}: {exc}") from exc
        except (openai.OpenAIError, ValueError) as exc:
            # ValueError covers a body that does not match the output format.
            error = f"{type(exc).__name__}: {exc}"
            continue
        if completion.choices and getattr(
            completion.choices[0].message, "refusal", None
        ):
            raise VerdictError("refused")
        parsed = completion.choices[0].message.parsed if completion.choices else None
        if parsed is not None:
            return parsed.model_dump()
        error = "the judge returned no structured verdict"
    raise JudgeError(f"no verdict after {ATTEMPTS} attempts; last: {error}")


def judge(record: dict[str, Any], response: str) -> tuple[dict[str, Any], str]:
    mode = os.environ.get("MMVU_JUDGE_MODE", "openai")
    if mode == "mock":
        return mock_judge(record, response), "mock"
    if mode != "openai":
        raise JudgeError(f"unknown MMVU_JUDGE_MODE {mode!r}")
    key = os.environ.get("MMVU_JUDGE_API_KEY")
    if not key:
        raise JudgeError("MMVU_JUDGE_API_KEY is empty")
    # Generated next to this file from the pinned upstream source.
    from upstream_judge import (  # ty: ignore[import-not-found]
        EvaluationOutput,
        prepare_evaluation_message,
    )

    model = os.environ.get("MMVU_JUDGE_MODEL") or DEFAULT_JUDGE_MODEL
    client = openai.OpenAI(
        api_key=key,
        base_url=os.environ.get("MMVU_JUDGE_BASE_URL") or None,
        timeout=REQUEST_TIMEOUT_SEC,
        max_retries=0,
    )
    messages = prepare_evaluation_message(record, response)
    return openai_judge(client, model, messages, EvaluationOutput), model


def write_json(path: Path, value: object) -> None:
    text = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8")


def verify(record: dict[str, Any], response_path: Path, logs: Path) -> int:
    logs.mkdir(parents=True, exist_ok=True)
    for name in (
        "reward.json",
        "reward.txt",
        "judge_result.json",
        "infrastructure_error.json",
    ):
        (logs / name).unlink(missing_ok=True)
    mock = os.environ.get("MMVU_JUDGE_MODE", "openai") == "mock"
    response, status = read_response(response_path)
    result: dict[str, Any] = {"id": record["id"], "status": status, "judge": None}
    correct = False
    if response is not None:
        try:
            verdict, used = judge(record, response)
        except JudgeError as exc:
            kind = str(exc) if isinstance(exc, VerdictError) else "judge_error"
            write_json(
                logs / "infrastructure_error.json",
                {"id": record["id"], "kind": kind, "error": str(exc)},
            )
            print(f"judge failure, no reward written: {exc}", file=sys.stderr)
            return 1
        correct = bool(verdict["correct"])
        status = "correct" if correct else "incorrect"
        result |= {"status": status, "judge": used, **verdict}
    write_json(logs / "judge_result.json", result)
    rewards = {
        "reward": float(correct),
        "judge_is_mock": float(mock),
        "no_submission": float(status in {"no_submission", "invalid_submission"}),
    }
    write_json(logs / "reward.json", rewards)
    print(json.dumps({**result, **rewards}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    question = json.loads(Path("/tests/question.json").read_text(encoding="utf-8"))
    sys.exit(verify(question, Path("/workspace/response.txt"), Path("/logs/verifier")))
