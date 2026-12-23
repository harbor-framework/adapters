"""Unit tests for the DeepSearchQA verifier (task-template/tests/grade.py).

Run with: cd src/deepsearchqa && uv run --with pytest pytest tests
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

GRADE_PY = Path(__file__).resolve().parents[1] / "src/deepsearchqa/task-template/tests/grade.py"


@pytest.fixture
def grade(monkeypatch, tmp_path):
    for name in ("DSQA_JUDGE_MODEL", "JUDGE_MODEL", "DSQA_EXACT_MATCH_SHORTCUT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DSQA_GROUND_TRUTH", str(tmp_path / "ground_truth.json"))
    monkeypatch.setenv("DSQA_ANSWER_PATH", str(tmp_path / "answer.txt"))
    monkeypatch.setenv("DSQA_LOG_DIR", str(tmp_path / "logs"))
    spec = importlib.util.spec_from_file_location("dsqa_grade", GRADE_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _verdict(details: dict, excessive: list | None = None) -> str:
    return json.dumps({"Answer Correctness": {
        "Explanation": "stub",
        "Correctness Details": details,
        "Excessive Answers": excessive or [],
    }})


def _run(grade, tmp_path, gold: str, response: str, judge_output: str | None = None):
    """Run grade.main() with a stubbed judge; return (rewards, details, judge_calls)."""
    (tmp_path / "ground_truth.json").write_text(json.dumps({
        "task_id": "t", "problem": "q", "answer": gold, "answer_type": "Single Answer",
    }))
    (tmp_path / "answer.txt").write_text(response)
    calls = []

    def fake_judge(prompt, model):
        calls.append(model)
        return judge_output if judge_output is not None else _verdict({gold: False})

    grade.call_judge = fake_judge
    assert grade.main() == 0
    logs = tmp_path / "logs"
    rewards = json.loads((logs / "reward.json").read_text())
    details = json.loads((logs / "grading_details.json").read_text())
    return rewards, details, calls


# ---------------------------------------------------------------- shortcut
def test_shortcut_is_off_by_default(grade, tmp_path):
    rewards, details, calls = _run(grade, tmp_path, gold="Paris", response="Paris",
                                   judge_output=_verdict({"Paris": True}))
    assert details["source"] == "llm_judge"
    assert calls, "an agent answer must reach the judge by default"
    assert rewards["f1"] == 1.0


def test_shortcut_when_enabled_skips_judge(grade, tmp_path, monkeypatch):
    monkeypatch.setenv("DSQA_EXACT_MATCH_SHORTCUT", "1")
    rewards, details, calls = _run(grade, tmp_path, gold="Paris, France", response="  paris,   FRANCE\n")
    assert details["source"] == "exact_match" and not calls
    assert rewards["f1"] == 1.0


@pytest.mark.parametrize("gold,response", [
    ("-5", "5"),                 # sign
    ("-3.2%", "3.2%"),           # sign with decimal
    ("3.5", "35"),               # decimal point
    ("1,000", "1000"),           # thousands separator
    ("U.S.", "US"),              # abbreviation punctuation
    ("O'Brien", "O Brien"),      # apostrophe
])
def test_shortcut_does_not_conflate_sign_or_punctuation(grade, tmp_path, monkeypatch, gold, response):
    monkeypatch.setenv("DSQA_EXACT_MATCH_SHORTCUT", "1")
    rewards, details, calls = _run(grade, tmp_path, gold=gold, response=response)
    assert details["source"] == "llm_judge", f"{response!r} must not exact-match {gold!r}"
    assert calls and rewards["f1"] == 0.0


# ------------------------------------------------------------------ parser
@pytest.mark.parametrize("value,found", [
    (True, True), (False, False),
    ("true", True), ("True", True), ("yes", True), ("1", True),
    ("false", False), ("False", False), ("no", False), ("0", False), ("", False),
])
def test_correctness_value_parsing(grade, value, found):
    parsed = grade.parse_judge_output(_verdict({"Paris": value}))
    assert parsed["correctness_details"] == {"Paris": found}


def test_quoted_false_scores_zero(grade, tmp_path):
    # FrontierAgent's judge applies bool() here and would give F1 = 1.
    rewards, _, _ = _run(grade, tmp_path, gold="Paris", response="Lyon",
                         judge_output=_verdict({"Paris": "false"}))
    assert rewards["f1"] == 0.0


def test_parser_tolerates_fences_and_trailing_commas(grade):
    raw = '```json\n{"Answer Correctness": {"Explanation": "x", ' \
          '"Correctness Details": {"A": true, "B": false,}, "Excessive Answers": ["C",]}}\n```'
    parsed = grade.parse_judge_output(raw)
    assert parsed["correctness_details"] == {"A": True, "B": False}
    assert parsed["excessive_answers"] == ["C"]


# ------------------------------------------------------------- judge model
@pytest.mark.parametrize("env,expected", [
    ({}, "gemini-2.5-flash"),
    ({"JUDGE_MODEL": "gpt-5-mini"}, "gpt-5-mini"),
    ({"DSQA_JUDGE_MODEL": "gpt-5-mini"}, "gpt-5-mini"),
    ({"DSQA_JUDGE_MODEL": "a", "JUDGE_MODEL": "b"}, "a"),
    ({"DSQA_JUDGE_MODEL": "", "JUDGE_MODEL": "b"}, "b"),  # task.toml forwards unset vars as ""
])
def test_judge_model_precedence(grade, env, expected):
    assert grade.resolve_judge_model(env) == expected


# ----------------------------------------------------------------- metrics
def test_empty_answer_scores_zero_without_judge(grade, tmp_path):
    rewards, details, calls = _run(grade, tmp_path, gold="Paris", response="   ")
    assert details["source"] == "empty_response" and not calls
    assert rewards["f1"] == 0.0 and rewards["fully_incorrect"] == 1


def test_set_answer_partial_with_extra(grade):
    scores = grade.score_from_counts(correct=2, expected=3, excessive=1)
    assert scores["precision"] == pytest.approx(2 / 3)
    assert scores["recall"] == pytest.approx(2 / 3)
    assert scores["partially_correct"] == 1 and scores["fully_correct"] == 0
