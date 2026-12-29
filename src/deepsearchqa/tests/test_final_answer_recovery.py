"""Tests for the parity worker's final-answer recovery (parity/final_answer_recovery.py).

Run with: cd src/deepsearchqa && uv run --with pytest pytest tests
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from deepsearchqa.parity import final_answer_recovery as far  # noqa: E402

# The five non-answers seen in the first parity runs (4 Harbor, 1 original).
DSML_347 = (
    "<｜DSML｜ calls>\n<｜DSML｜ invoke name=\"bash\">\n<｜DSML｜ parameter name=\"command\" "
    "string=\"true\">cd /workspace && cat within15.txt</｜DSML｜ parameter>\n</｜DSML｜ invoke>\n"
    "</｜DSML｜ calls>"
)
PLAN_267_H1 = ("I'll work through this puzzle step by step. Let me start by identifying the sitcom "
               "and the Ivor Novello angle.")
PLAN_267_H2 = "Let me verify the Ivor Novello details and the Derry Girls end credits song precisely."
PLAN_267_O3 = ("The sitcom is **Derry Girls**. Now let me find its end credits song and the Ivor "
               "Novello nominations.")


# ------------------------------------------------------------------ detection
@pytest.mark.parametrize("answer,reason", [
    ("", "empty"),
    ("   \n", "empty"),
    (None, "empty"),
    (DSML_347, "tool_markup"),
    ("<tool_call>{\"name\": \"bash\"}</tool_call>", "tool_markup"),
    (PLAN_267_H1, "unfinished"),
    (PLAN_267_H2, "unfinished"),
    (PLAN_267_O3, "unfinished"),
])
def test_non_answers_are_detected(answer, reason):
    assert far.needs_recovery(answer) == reason


@pytest.mark.parametrize("answer", [
    "Paris",
    "**Switzerland** is the only country that fits all four criteria.",
    "**Paris.** Let me know if you need anything else.",
    "Belgium, France, Italy",
    # long answers that mention a plan in passing are left alone
    "Let me summarize. " + "The answer is Belgium and France. " * 30 + "I will note the sources below.",
    "Both deliverables are in `/outputs`. Here are the results.\n\n| Rank | Campus |\n|---|---|\n| 1 | Klein |",
])
def test_real_answers_are_not_flagged(answer):
    assert far.needs_recovery(answer) is None


# ------------------------------------------------------------ context building
def _call(cid: str) -> dict:
    return {"id": cid, "type": "function", "function": {"name": "bash", "arguments": "{}"}}


def _trajectory(n_turns: int, final: dict | None, tool_result: str = "ok") -> list[dict]:
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "# Task\n\nQ?"}]
    for i in range(n_turns):
        msgs.append({"role": "assistant", "content": "", "tool_calls": [_call(f"c{i}")],
                     "usage": {"x": 1}, "finish_reason": "tool_calls"})
        msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": tool_result})
    if final is not None:
        msgs.append(final)
    return msgs


def _assert_valid(msgs: list[dict]) -> None:
    pending: set[str] = set()
    for m in msgs:
        if m["role"] == "tool":
            assert m["tool_call_id"] in pending, "tool result without its request"
            pending.discard(m["tool_call_id"])
        else:
            assert not pending, "tool request without its result"
            pending = {c["id"] for c in m.get("tool_calls") or []}
    assert not pending


def test_context_drops_bad_final_reply_and_keeps_history():
    traj = _trajectory(3, {"role": "assistant", "content": DSML_347})
    msgs = far.build_recovery_messages(traj, DSML_347)
    _assert_valid(msgs)
    assert [m["role"] for m in msgs[:2]] == ["system", "user"]
    assert msgs[-1] == {"role": "user", "content": far.RECOVERY_PROMPT}
    assert msgs[-2]["role"] == "tool"  # the DSML reply was dropped
    assert all(set(m) <= far._KEEP_KEYS for m in msgs)  # usage / finish_reason stripped


def test_context_drops_dangling_tool_request():
    traj = _trajectory(2, {"role": "assistant", "content": "", "tool_calls": [_call("late")]})
    msgs = far.build_recovery_messages(traj, "")
    _assert_valid(msgs)
    assert not any(c["id"] == "late" for m in msgs for c in m.get("tool_calls") or [])


def test_context_respects_budget_without_orphans(monkeypatch):
    monkeypatch.setattr(far, "TAIL_CHAR_BUDGET", 2_000)
    traj = _trajectory(200, {"role": "assistant", "content": PLAN_267_H2}, tool_result="x" * 300)
    msgs = far.build_recovery_messages(traj, PLAN_267_H2)
    _assert_valid(msgs)
    tail = msgs[2:-1]
    assert tail and tail[0]["role"] == "assistant"
    assert sum(far._size(m) for m in tail) <= 2_000


def test_long_tool_results_are_clipped():
    traj = _trajectory(1, None, tool_result="y" * 50_000)
    msgs = far.build_recovery_messages(traj, "")
    tool = next(m for m in msgs if m["role"] == "tool")
    assert len(tool["content"]) < far.TOOL_RESULT_CHAR_LIMIT + 50


# ------------------------------------------------------------------ recovery
def _agent_dir(tmp_path: Path, messages: list[dict]) -> Path:
    traj_dir = tmp_path / "trajectories"
    traj_dir.mkdir()
    (traj_dir / "react_agent.json").write_text(json.dumps({"messages": messages, "tools": [{"type": "function"}]}))
    return tmp_path


def test_good_answer_is_untouched(tmp_path):
    def boom(*_):
        raise AssertionError("must not call the model")
    rec = far.recover_final_answer(tmp_path, "Paris", boom)
    assert rec == {"triggered": False, "reason": None, "applied": False, "answer": "Paris"}


def test_recovered_answer_replaces_non_answer(tmp_path):
    agent_dir = _agent_dir(tmp_path, _trajectory(2, {"role": "assistant", "content": PLAN_267_H2}))
    seen = {}

    def complete(messages, tools):
        seen["last"] = messages[-1]["content"]
        seen["tools"] = tools
        return "  The song was written for *Hair*.  "

    rec = far.recover_final_answer(agent_dir, PLAN_267_H2, complete)
    assert rec["applied"] and rec["answer"] == "The song was written for *Hair*."
    assert seen["last"] == far.RECOVERY_PROMPT and seen["tools"] == [{"type": "function"}]
    assert (agent_dir / "final_answer_recovered.txt").read_text() == rec["answer"]


def test_exactly_one_request_no_retry(tmp_path):
    # Reviewer's case: a stub that returns "" first and a valid answer second.
    # Only the first reply is ever requested; it is rejected and the original kept.
    agent_dir = _agent_dir(tmp_path, _trajectory(1, {"role": "assistant", "content": DSML_347}))
    replies = iter(["", "A valid answer that must never be requested."])
    calls = []

    def complete(messages, tools):
        calls.append(1)
        return next(replies)

    rec = far.recover_final_answer(agent_dir, DSML_347, complete)
    assert len(calls) == 1
    assert not rec["applied"] and rec["answer"] == DSML_347
    assert rec["request"] == {"chars": 0, "rejected": "empty"}
    assert not (agent_dir / "final_answer_recovered.txt").exists()


def test_failed_request_keeps_original(tmp_path):
    agent_dir = _agent_dir(tmp_path, _trajectory(1, {"role": "assistant", "content": DSML_347}))
    calls = []

    def complete(messages, tools):
        calls.append(1)
        raise RuntimeError("gateway down")

    rec = far.recover_final_answer(agent_dir, DSML_347, complete)
    assert len(calls) == 1
    assert not rec["applied"] and rec["answer"] == DSML_347
    assert "gateway down" in rec["request"]["error"]


def test_missing_trajectory_keeps_original(tmp_path):
    rec = far.recover_final_answer(tmp_path, "", lambda *_: "x")
    assert rec["triggered"] and not rec["applied"] and rec["error"] == "no trajectory"


def test_request_disables_thinking_and_tool_calls(monkeypatch):
    captured = {}

    class FakeCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            msg = type("M", (), {"content": "answer"})()
            return type("R", (), {"choices": [type("C", (), {"message": msg})()]})()

    class FakeOpenAI:
        def __init__(self, **kwargs):
            captured["client"] = kwargs
            self.chat = type("Chat", (), {"completions": FakeCompletions()})()

    monkeypatch.setitem(sys.modules, "openai", type("mod", (), {"OpenAI": FakeOpenAI}))
    monkeypatch.setenv("OPENAI_MODEL", "deepseek-test")
    assert far._default_complete([{"role": "user", "content": "q"}], [{"type": "function"}]) == "answer"
    assert captured["tool_choice"] == "none"
    assert captured["extra_body"] == {"chat_template_kwargs": {"enable_thinking": False}}
    assert captured["model"] == "deepseek-test" and captured["max_tokens"] == far.MAX_TOKENS
    assert captured["client"]["max_retries"] == 0


# ------------------------------------------------------------------ worker switch
WORKER = Path(__file__).resolve().parents[1] / "src/deepsearchqa/parity/frontier_worker.py"


def test_worker_recovery_is_off_unless_enabled():
    src = WORKER.read_text()
    assert 'os.environ.get("DSQA_FINAL_ANSWER_RECOVERY", "0") == "1"' in src
