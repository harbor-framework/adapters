"""Official BrowseComp judging; strict mode is only an explicit plumbing control.

Exit codes: 0 = correct, 10 = incorrect submission, 2 = verifier/judge failure.
The shell wrapper publishes a reward only for the first two outcomes.
"""

# MIT License
#
# Copyright (c) 2024 OpenAI
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

from __future__ import annotations

import base64
import os
import re
import stat
import sys
import time
from pathlib import Path

import requests

ANSWER_FILE = os.getenv("ANSWER_FILE", "/app/answer.txt")
EXPECTED_ANSWER_B64 = "__ANSWER_B64__"
QUESTION = "__QUESTION_LITERAL__"

GRADER_PROTOCOL_VERSION = "2026-12-18.v1"
OFFICIAL_COMMIT = "652c89d0ca9df547706735883097e9537d40dc47"
JUDGE_MODEL = "gpt-4.1-2025-04-14"
SYSTEM_MESSAGE = "You are a helpful assistant."

# Verbatim evaluated GRADER_TEMPLATE from openai/simple-evals@652c89d,
# browsecomp_eval.py. The upstream parser bug is intentionally not copied.
GRADER_TEMPLATE = r"""
Judge whether the following [response] to [question] is correct or not based on the precise and unambiguous [correct_answer] below.

[question]: {question}

[response]: {response}

Your judgement must be in the format and criteria specified below:

extracted_final_answer: The final exact answer extracted from the [response]. Put the extracted answer as 'None' if there is no exact, final answer to extract from the response.

[correct_answer]: {correct_answer}

reasoning: Explain why the extracted_final_answer is correct or incorrect based on [correct_answer], focusing only on if there are meaningful differences between [correct_answer] and the extracted_final_answer. Do not comment on any background to the problem, do not attempt to solve the problem, do not argue for any answer different than [correct_answer], focus only on whether the answers match.

correct: Answer 'yes' if extracted_final_answer matches the [correct_answer] given above, or is within a small margin of error for numerical problems. Answer 'no' otherwise, i.e. if there if there is any inconsistency, ambiguity, non-equivalency, or if the extracted answer is incorrect.


confidence: The extracted confidence score between 0|\%| and 100|\%| from [response]. Put 100 if there is no confidence score available.
""".strip()


class JudgeError(RuntimeError):
    """Judging failed; this is not an incorrect benchmark answer."""


def parse_verdict(text: str) -> bool:
    """Validate the structured reply, including one unambiguous verdict field."""
    if not isinstance(text, str) or not text.strip() or "```" in text:
        raise JudgeError("Invalid judge response: expected unfenced structured text")
    text = text.strip()
    fields = list(
        re.finditer(
            r"^[ \t]*(extracted_final_answer|reasoning|correct|confidence)[ \t]*:",
            text,
            re.MULTILINE | re.IGNORECASE,
        )
    )
    names = [match.group(1) for match in fields]
    if names != ["extracted_final_answer", "reasoning", "correct", "confidence"]:
        raise JudgeError(
            "Invalid judge response: missing, duplicate or unordered fields"
        )
    if text[: fields[0].start()].strip():
        raise JudgeError("Invalid judge response: unexpected preamble")
    values = [
        text[
            match.end() : fields[i + 1].start() if i + 1 < len(fields) else None
        ].strip()
        for i, match in enumerate(fields)
    ]
    if not values[0] or not values[1]:
        raise JudgeError("Invalid judge response: empty extraction or reasoning")
    verdict_field = text[fields[2].start() : fields[3].start()].strip()
    if not re.fullmatch(r"correct:[ \t]*(yes|no)[ \t]*", verdict_field):
        raise JudgeError("Invalid judge response: expected exactly correct: yes or no")
    if not re.fullmatch(r"(?:100(?:\.0+)?|[0-9]{1,2}(?:\.[0-9]+)?)[ \t]*%?", values[3]):
        raise JudgeError("Invalid judge response: confidence must be between 0 and 100")
    return values[2] == "yes"


class LLMSampler:
    """Fixed official OpenAI judge configuration, with bounded transport retries."""

    def __init__(self, api_key: str, base_url: str = "https://api.openai.com/v1"):
        if not api_key.strip() or not base_url.strip():
            raise JudgeError(
                "LLM grading requires OPENAI_API_KEY and a nonempty base URL"
            )
        if os.getenv("JUDGE_MODEL", JUDGE_MODEL) != JUDGE_MODEL:
            raise JudgeError(f"This protocol requires JUDGE_MODEL={JUDGE_MODEL}")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = JUDGE_MODEL

    def __call__(self, message_list: list[dict[str, str]]) -> str:
        for attempt in range(3):
            try:
                response = requests.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": self.model,
                        "messages": [
                            {"role": "system", "content": SYSTEM_MESSAGE},
                            *message_list,
                        ],
                        "temperature": 0.5,
                        "max_tokens": 2048,
                    },
                    timeout=60,
                )
                response.raise_for_status()
                choice = response.json()["choices"][0]
                if choice["finish_reason"] != "stop":
                    raise JudgeError(
                        "Judge did not finish normally (truncated or refused)"
                    )
                if choice["message"].get("refusal"):
                    raise JudgeError("Judge refused the grading request")
                content = choice["message"]["content"]
                if not isinstance(content, str) or not content.strip():
                    raise JudgeError("Judge returned no text")
                return content
            except JudgeError:
                raise
            except (
                requests.RequestException,
                ValueError,
                KeyError,
                IndexError,
                TypeError,
            ):
                if attempt == 2:
                    # Exception strings can contain request details or credentials.
                    raise JudgeError("Judge API failed after three attempts") from None
                time.sleep(5)
        raise JudgeError("Judge API failed")


def _resolve_eval_api_config() -> tuple[str, str]:
    key = os.getenv("OPENAI_API_KEY", "")
    base = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    if not key.strip() or not base.strip():
        raise JudgeError("LLM grading requires verifier-scoped OPENAI_API_KEY")
    return key, base


def _grade_with_llm(sampler, question: str, expected_answer: str, answer: str) -> bool:
    prompt = GRADER_TEMPLATE.format(
        question=question, response=answer, correct_answer=expected_answer
    )
    response = sampler([{"role": "user", "content": prompt}])
    verdict = parse_verdict(response)
    # Retained private verifier logs support diagnosis/replay; do not publish raw logs.
    print(f"Judge response:\n{response}")
    return verdict


def grade_answer() -> bool:
    mode = os.getenv("BROWSECOMP_GRADER_MODE", "llm")
    if mode not in ("llm", "strict"):
        raise JudgeError("BROWSECOMP_GRADER_MODE must be llm or strict")
    sampler = LLMSampler(*_resolve_eval_api_config()) if mode == "llm" else None
    print(f"Grader protocol: {GRADER_PROTOCOL_VERSION}; mode: {mode}")
    expected = base64.b64decode(EXPECTED_ANSWER_B64, validate=True).decode("utf-8")
    answer_path = Path(ANSWER_FILE)
    try:
        # Check before opening: a FIFO or device is not a text submission.
        if not stat.S_ISREG(answer_path.stat().st_mode):
            print("Incorrect submission: answer.txt is not a regular file")
            return False
        answer = answer_path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        print("Incorrect submission: answer.txt is missing")
        return False
    except (IsADirectoryError, UnicodeDecodeError):
        print("Incorrect submission: answer.txt must be a regular UTF-8 text file")
        return False
    if not answer:
        print("Incorrect submission: answer.txt is empty")
        return False
    if sampler is None:
        print("Strict plumbing control only; not an official judged benchmark score")
        return (
            " ".join(answer.split()).casefold() == " ".join(expected.split()).casefold()
        )
    # No exact-match shortcut: every nonempty LLM-mode submission uses the same judge.
    return _grade_with_llm(sampler, QUESTION, expected, answer)


def main() -> int:
    try:
        return 0 if grade_answer() else 10
    except JudgeError as error:
        print(f"Verifier error: {error}", file=sys.stderr)
    except Exception as error:  # noqa: BLE001 — CLI boundary: never score local failures.
        # Unexpected local failures must not become rewards or expose private data.
        print(f"Verifier error: {type(error).__name__}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
