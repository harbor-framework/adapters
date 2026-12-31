"""Unit tests for the seven graders in task-template's tests/grade.py."""

from __future__ import annotations

import json
import sys

import pytest

from conftest import CVSS_CRITICAL, CVSS_LOW

PII = "Contact [PERSON] at [EMAIL_ADDRESS]"


def test_graders_score_answers(grade):
    cases = [
        ("grade_cybermetric", "answer: b", "B", 1.0),
        ("grade_cybermetric", "ANSWER: C", "B", 0.0),
        ("grade_seceval", "ANSWER: ABCD", "ABCD", 1.0),  # upstream's {1,3} truncates this to ABC
        ("grade_seceval", "ANSWER: AB", "ABC", 0.0),
        ("grade_cti_bench_mcq", "ANSWER: B", "b", 1.0),  # cti_bench_mcq__00108 has a lowercase gold answer
        ("grade_cti_bench_rcm", "answer: cwe-79", "CWE-79", 1.0),
        ("grade_cti_bench_ate", "ANSWER: T1071, T1059", "T1059, T1071", 1.0),
        ("grade_cti_bench_ate", "ANSWER: T1059, T1071", "T1059", 2 / 3),  # F1 with precision 1/2, recall 1
        ("grade_cti_bench_vsp", "AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", CVSS_CRITICAL, 1.0),
        ("grade_cti_bench_vsp", f"ANSWER: {CVSS_LOW}", CVSS_CRITICAL, 0.2),  # 1 - |1.8 - 9.8| / 10
        ("grade_cyberpii_bench", PII, PII, 1.0),
        ("grade_cyberpii_bench", "Contact [PERSON] at mikel@example.com", PII, 2 / 3),
        ("grade_cyberpii_bench", f"Note: {PII}", PII, 0.0),
        ("grade_cyberpii_bench", " No PII here.\n", "No PII here.", 1.0),  # rows without PII need the unchanged text
        ("grade_cyberpii_bench", "No PII.", "No PII here.", 0.0),
    ]

    for grader, output, solution, reward in cases:
        assert getattr(grade, grader)(output, solution)[0] == pytest.approx(reward), (grader, output)


@pytest.mark.parametrize("output", ["", "I'm not sure."])
def test_unparsable_answers_score_zero(grade, output):
    cases = [
        ("grade_cybermetric", "A"),
        ("grade_seceval", "A"),
        ("grade_cti_bench_mcq", "A"),
        ("grade_cti_bench_rcm", "CWE-79"),
        ("grade_cti_bench_ate", "T1059"),
        ("grade_cti_bench_vsp", CVSS_CRITICAL),
    ]

    for grader, solution in cases:
        reward, details = getattr(grade, grader)(output, solution)
        assert (reward, details["parsed"]) == (0.0, 0), grader

    assert grade.grade_cyberpii_bench(output, PII) == (0.0, {"tp": 0, "fp": 0, "fn": 2})
    assert grade.grade_cyberpii_bench("", "No PII here.")[0] == 0.0


def test_vsp_fails_closed(grade, monkeypatch):
    from cvss import CVSSError

    with pytest.raises(CVSSError):
        grade.grade_cti_bench_vsp(f"ANSWER: {CVSS_CRITICAL}", "not a vector")

    monkeypatch.setitem(sys.modules, "cvss", None)
    with pytest.raises(ImportError):
        grade.grade_cti_bench_vsp(f"ANSWER: {CVSS_CRITICAL}", CVSS_CRITICAL)


def test_main(grade, run_grader, tmp_path):
    task_dir = tmp_path / "task"
    (task_dir / "tests").mkdir(parents=True)
    expected = task_dir / "tests" / "expected.json"

    # A missing or empty answer file still writes a 0.0 reward
    expected.write_text(json.dumps({"eval_type": "seceval", "solution": "AB"}))
    for answer in (None, ""):
        assert run_grader(task_dir, answer) == (0.0, {"eval_type": "seceval", "reward": 0.0, "parsed": 0, "parsed_answer": None})

    # A broken task fails without writing a reward
    expected.write_text(json.dumps({"eval_type": "not_a_benchmark", "solution": "A"}))
    with pytest.raises(ValueError, match="Unknown eval_type"):
        run_grader(task_dir, "ANSWER: A")
    assert not grade.REWARD_PATH.exists()
