"""Tests for task generation (answer_type stays hidden) and parity re-grading.

Run with: cd src/deepsearchqa && uv run --with pytest pytest tests
"""

from __future__ import annotations

import csv
import json
import sys
import tomllib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from deepsearchqa.adapter import DeepSearchQAAdapter  # noqa: E402
from deepsearchqa.parity import regrade_harbor  # noqa: E402

ROWS = [
    {"problem": "Which EU countries ...?", "problem_category": "Geography",
     "answer": "Belgium, France", "answer_type": "Set Answer"},
    {"problem": "What was the change ...?", "problem_category": "Finance & Economics",
     "answer": "-5", "answer_type": "Single Answer"},
]


@pytest.fixture
def generated(tmp_path) -> Path:
    src = tmp_path / "DSQA-full.csv"
    with src.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(ROWS[0]))
        writer.writeheader()
        writer.writerows(ROWS)
    out = tmp_path / "datasets"
    DeepSearchQAAdapter(output_dir=out, source_csv=src).run()
    return out


def test_answer_type_not_in_agent_visible_files(generated):
    for task_dir in sorted(generated.iterdir()):
        toml_text = (task_dir / "task.toml").read_text()
        meta = tomllib.loads(toml_text)
        assert "answer_type" not in meta.get("metadata", {})
        assert not {"set-answer", "single-answer"} & set(meta["task"]["keywords"])
        for path in (task_dir / "task.toml", task_dir / "instruction.md"):
            text = path.read_text().lower()
            assert "set answer" not in text and "single answer" not in text, path
        # The label is kept for the verifier only.
        gt = json.loads((task_dir / "tests" / "ground_truth.json").read_text())
        assert gt["answer_type"] in {"Set Answer", "Single Answer"}


def test_task_toml_forwards_judge_vars_without_forcing_default(generated):
    env = tomllib.loads((generated / "deepsearchqa-000" / "task.toml").read_text())["verifier"]["env"]
    assert env["DSQA_JUDGE_MODEL"] == "${DSQA_JUDGE_MODEL:-}"
    assert env["JUDGE_MODEL"] == "${JUDGE_MODEL:-}"
    assert env["DSQA_EXACT_MATCH_SHORTCUT"] == "${DSQA_EXACT_MATCH_SHORTCUT:-0}"


# ----------------------------------------------------------------- regrade
def _trial(job: Path, name: str, task_dir: Path, exc: str | None = None,
           host_answer: str | None = None, verifier_response: str | None = None) -> Path:
    trial = job / f"{name}__abc"
    (trial / "agent").mkdir(parents=True)
    (trial / "verifier").mkdir()
    (trial / "config.json").write_text(json.dumps({"task": {"path": str(task_dir)}}))
    (trial / "result.json").write_text(json.dumps(
        {"exception_info": {"exception_type": exc} if exc else None}))
    if host_answer is not None:
        (trial / "agent" / "answer.txt").write_text(host_answer)
    if verifier_response is not None:
        (trial / "verifier" / "grading_details.json").write_text(
            json.dumps({"response": verifier_response}))
    return trial


@pytest.fixture
def stub_judge(monkeypatch):
    """Grade with a stub judge that finds an item iff its text is in the response."""
    monkeypatch.setenv("DSQA_JUDGE_MODEL", "stub-model")
    monkeypatch.setenv("OPENAI_API_KEY", "unused")
    seen = []

    def fake_run(cmd, env, capture_output, text):
        gt = json.loads(Path(env["DSQA_GROUND_TRUTH"]).read_text())
        response = Path(env["DSQA_ANSWER_PATH"]).read_text().strip()
        seen.append((env["DSQA_JUDGE_MODEL"], response))
        out = Path(env["DSQA_LOG_DIR"])
        items = [a.strip() for a in gt["answer"].split(",")]
        found = sum(bool(response) and a in response for a in items)
        f1 = found / len(items)
        (out / "reward.json").write_text(json.dumps({"f1": f1, "fully_correct": int(f1 == 1)}))
        (out / "grading_details.json").write_text(json.dumps({"source": "stub"}))

        class P:
            returncode, stdout, stderr = 0, "", ""
        return P()

    monkeypatch.setattr(regrade_harbor.subprocess, "run", fake_run)
    return seen


def test_regrade_uses_host_copy_then_verifier_response(generated, tmp_path, stub_judge):
    job = tmp_path / "job"
    task = generated / "deepsearchqa-000"
    frontier = regrade_harbor.regrade_trial(
        _trial(job, "frontier", task, host_answer="Belgium, France"))
    codex = regrade_harbor.regrade_trial(
        _trial(job, "codex", task, verifier_response="Belgium and France"))
    assert frontier["f1"] == 1.0 and codex["f1"] == 1.0
    assert stub_judge == [("stub-model", "Belgium, France"), ("stub-model", "Belgium and France")]


def test_regrade_flags_missing_answer_instead_of_scoring_zero(generated, tmp_path, stub_judge):
    row = regrade_harbor.regrade_trial(
        _trial(tmp_path / "job", "lost", generated / "deepsearchqa-000"))
    assert row["f1"] is None and row["excluded"] == "missing_answer"
    assert not stub_judge


def test_regrade_agent_timeout_without_answer_scores_empty(generated, tmp_path, stub_judge):
    row = regrade_harbor.regrade_trial(
        _trial(tmp_path / "job", "slow", generated / "deepsearchqa-000", exc="AgentTimeoutError"))
    assert row["f1"] == 0.0
    assert stub_judge == [("stub-model", "")]


@pytest.mark.parametrize("env,expected", [
    ({}, "gemini-2.5-flash"),
    ({"JUDGE_MODEL": "b"}, "b"),
    ({"DSQA_JUDGE_MODEL": "a", "JUDGE_MODEL": "b"}, "a"),
])
def test_regrade_judge_model_precedence(monkeypatch, env, expected):
    for name in ("DSQA_JUDGE_MODEL", "JUDGE_MODEL"):
        monkeypatch.delenv(name, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert regrade_harbor._judge_model() == expected
