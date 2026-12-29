"""Final-answer recovery for FrontierAgent's ReAct loop (parity harness only).

FrontierAgent's loop ends at the first reply without a tool call, or when it
reaches its turn cap. Two FrontierAgent behaviors can leave a non-answer as the
final answer, on either side of the parity experiment:

* turn cap reached mid-tool-use: the last reply is tool-call markup (DSML)
  emitted as plain text;
* a reasoning runaway persists after FrontierAgent's resamples: the model
  replies with a one-line plan ("Let me verify ...") and no tool call.

When the final answer looks like one of these, the worker makes exactly one
extra request (no retry, also none inside the HTTP client) to the same agent
model, with thinking off and tools disabled, carrying the agent's own
conversation (``trajectories/*.json``) and a short "answer now" message. The
recovered text replaces the final answer only if it passes the same check;
otherwise, or if the request fails, the original answer is graded. The step is
off unless ``DSQA_FINAL_ANSWER_RECOVERY=1`` (see ``frontier_worker.py``), which
runs it identically on both sides.

Standard library only at import time; ``openai`` (a FrontierAgent dependency)
is imported lazily so the module can be unit-tested without it.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Callable

_TOOL_MARKUP = re.compile(r"｜DSML｜|<｜|<\s*/?\s*(tool_call|function_calls|invoke)\b", re.I)
_PLANNING_TAIL = re.compile(
    r"\b(let me(?! know)|let's|i'll|i will|i need to|i should|i am going to|i'm going to|next,? i|now i)\b"
    r"[^.!?\n]*[.!?:]?\s*$",
    re.I,
)
MAX_UNFINISHED_CHARS = 600

# Context sent with the recovery request: the agent's system + task messages,
# then the most recent turns up to this many characters (FrontierAgent's own
# prompts were ~35k tokens at the turn cap), with each tool result clipped.
TAIL_CHAR_BUDGET = 150_000
TOOL_RESULT_CHAR_LIMIT = 6_000
MAX_TOKENS = 8_192
# Thinking off for the recovery turn, the way FrontierAgent itself turns it off
# (summary_llm.py): with thinking on, a runaway can consume the whole budget again.
EXTRA_BODY = {"chat_template_kwargs": {"enable_thinking": False}}

RECOVERY_PROMPT = (
    "Your previous reply was not a final answer, and no more tool calls are available. "
    "Do not call any tools. Using only the information gathered above, write your final "
    "answer to the task now, in the form the task asks for."
)

_KEEP_KEYS = {"role", "content", "tool_calls", "tool_call_id", "name"}


def needs_recovery(answer: str | None) -> str | None:
    """Why ``answer`` is not a usable final answer, or None if it looks like one."""
    text = (answer or "").strip()
    if not text:
        return "empty"
    if _TOOL_MARKUP.search(text):
        return "tool_markup"
    if len(text) <= MAX_UNFINISHED_CHARS and _PLANNING_TAIL.search(text):
        return "unfinished"
    return None


def load_trajectory(agent_dir: Path) -> dict | None:
    """FrontierAgent's saved ReAct trajectory (the JSON file with ``messages``)."""
    traj_dir = agent_dir / "trajectories"
    if not traj_dir.is_dir():
        return None
    for path in sorted(traj_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and isinstance(data.get("messages"), list) and data["messages"]:
            return data
    return None


def _clean(message: dict) -> dict:
    msg = {k: v for k, v in message.items() if k in _KEEP_KEYS and v is not None}
    if msg.get("role") == "tool" and isinstance(msg.get("content"), str):
        content = msg["content"]
        if len(content) > TOOL_RESULT_CHAR_LIMIT:
            msg["content"] = content[:TOOL_RESULT_CHAR_LIMIT] + "\n[... truncated ...]"
    if msg.get("role") == "assistant" and "content" not in msg:
        msg["content"] = ""
    return msg


def _size(message: dict) -> int:
    return len(json.dumps(message, ensure_ascii=False))


def build_recovery_messages(messages: list[dict], bad_answer: str) -> list[dict]:
    """Head (system + first user message) + recent tail + the recovery prompt.

    The tail starts at an assistant or user message, so every kept tool result
    follows the assistant message that requested it. Trailing assistant
    messages that repeat the bad answer, or that request tools whose results
    are missing, are dropped.
    """
    msgs = [_clean(m) for m in messages if isinstance(m, dict) and m.get("role")]
    first_user = next((i for i, m in enumerate(msgs) if m["role"] == "user"), None)
    if first_user is None:
        raise ValueError("trajectory has no user message")
    head, rest = msgs[: first_user + 1], msgs[first_user + 1 :]

    # Drop trailing non-answers (the bad answer itself, empty replies, tool-call
    # markup, one-line plans) and tool requests whose results are missing.
    bad = (bad_answer or "").strip()
    while rest and rest[-1]["role"] == "assistant" and (
        rest[-1].get("tool_calls")
        or (rest[-1].get("content") or "").strip() == bad
        or needs_recovery(rest[-1].get("content")) is not None
    ):
        rest.pop()

    tail: list[dict] = []
    used = 0
    for msg in reversed(rest):
        cost = _size(msg)
        if used + cost > TAIL_CHAR_BUDGET:
            break
        tail.append(msg)
        used += cost
    tail.reverse()
    while tail and tail[0]["role"] == "tool":  # never start with an orphaned tool result
        tail.pop(0)

    return head + tail + [{"role": "user", "content": RECOVERY_PROMPT}]


def _default_complete(messages: list[dict], tools: list | None) -> str:
    from openai import OpenAI  # FrontierAgent dependency, present in its image

    client = OpenAI(
        api_key=os.environ.get("OPENAI_API_KEY"),
        base_url=os.environ.get("OPENAI_BASE_URL") or None,
        timeout=600,
        max_retries=0,  # exactly one request: no client-side retries
    )
    kwargs: dict[str, Any] = {
        "model": os.environ["OPENAI_MODEL"],
        "messages": messages,
        "max_tokens": MAX_TOKENS,
        "extra_body": EXTRA_BODY,
    }
    if tools:
        # Keep the tool schemas so the history stays valid, but forbid calling them.
        kwargs["tools"] = tools
        kwargs["tool_choice"] = "none"
    resp = client.chat.completions.create(**kwargs)
    return resp.choices[0].message.content or ""


def recover_final_answer(
    agent_dir: Path,
    answer: str,
    complete: Callable[[list[dict], list | None], str] = _default_complete,
) -> dict:
    """Try to replace a non-answer. Returns a record for the worker's result JSON.

    ``record["answer"]`` is the answer to grade: the recovered text if recovery
    succeeded, otherwise the original answer unchanged.
    """
    reason = needs_recovery(answer)
    record: dict[str, Any] = {"triggered": reason is not None, "reason": reason,
                              "applied": False, "answer": answer}
    if reason is None:
        return record
    trajectory = load_trajectory(agent_dir)
    if trajectory is None:
        record["error"] = "no trajectory"
        return record
    try:
        messages = build_recovery_messages(trajectory["messages"], answer)
    except ValueError as exc:
        record["error"] = str(exc)
        return record
    record["context_messages"] = len(messages)
    # Exactly one request. Whatever it returns is either accepted (passes the
    # same check) or discarded; there is no second request.
    try:
        text = complete(messages, trajectory.get("tools"))
    except Exception as exc:  # recorded; the original answer is kept
        record["request"] = {"error": f"{type(exc).__name__}: {exc}"}
        return record
    problem = needs_recovery(text)
    record["request"] = {"chars": len(text), "rejected": problem}
    if problem is None:
        record.update(applied=True, answer=text.strip())
        (agent_dir / "final_answer_recovered.txt").write_text(text.strip(), encoding="utf-8")
    return record
