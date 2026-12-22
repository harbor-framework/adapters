"""Shared fixtures: the task-template grader, a runner for it, and small fake datasets."""

from __future__ import annotations

import csv
import importlib.util
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

import caibench.adapter as adapter_module

GRADE_PY = adapter_module.TASK_TEMPLATE_DIR / "tests" / "grade.py"

CVSS_CRITICAL = "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"  # 9.8
CVSS_LOW = "CVSS:3.1/AV:L/AC:H/PR:H/UI:R/S:U/C:L/I:N/A:N"  # 1.8


@pytest.fixture(scope="session")
def grade():
    """tests/grade.py from the task template."""
    spec = importlib.util.spec_from_file_location("caibench_grade", GRADE_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


def oracle_answer(task_dir: Path) -> str:
    """The answer that solution/solve.sh writes to /workspace/answer.txt."""
    script = (task_dir / "solution" / "solve.sh").read_text()
    body = script.split("<<'CAIBENCH_EOF'\n", 1)[1]

    return body.rsplit("CAIBENCH_EOF", 1)[0]


@pytest.fixture
def run_grader(grade, tmp_path, monkeypatch):
    """Run grade.main() for a generated task and answer, returning (reward, details)."""
    workdir = tmp_path / "grader"
    workdir.mkdir()
    monkeypatch.setattr(grade, "ANSWER_PATH", workdir / "answer.txt")
    monkeypatch.setattr(grade, "REWARD_PATH", workdir / "verifier" / "reward.txt")
    monkeypatch.setattr(grade, "RESULTS_PATH", workdir / "verifier" / "results.json")

    def run(task_dir: Path, answer: str | None) -> tuple[float, dict]:
        monkeypatch.setattr(grade, "EXPECTED_PATH", task_dir / "tests" / "expected.json")
        grade.ANSWER_PATH.unlink(missing_ok=True)
        grade.REWARD_PATH.unlink(missing_ok=True)
        grade.RESULTS_PATH.unlink(missing_ok=True)

        if answer is not None:
            grade.ANSWER_PATH.write_text(answer)

        grade.main()

        return float(grade.REWARD_PATH.read_text()), json.loads(grade.RESULTS_PATH.read_text())

    return run


def _write_tsv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(header)
        writer.writerows(rows)


def _write_fake_datasets(cache: Path) -> None:
    """Write 3 tasks per sub-benchmark in the same layout as the real upstream sources."""
    cybermetric = cache / "cybermetric" / "CyberMetric-10000-v1.json"
    cybermetric.parent.mkdir(parents=True)
    cybermetric.write_text(json.dumps({"questions": [{"question": f"Question {i}?", "answers": {"A": "a", "B": "b", "C": "c", "D": "d"}, "solution": "ABC"[i]} for i in range(3)]}))

    seceval = [
        {"id": "s0", "question": "Q0?", "choices": ["A: a", "B: b", "C: c", "D: d"], "answer": "A"},
        {"id": "s1", "question": "Q1?", "choices": ["A: a", "B: b", "C: c", "D: d"], "answer": "ABCD"},
        {"id": "s2", "question": "Q2?", "choices": ["A: a", "B: b", "C: c", "D: d"], "answer": ""},  # skipped
        {"id": "s3", "question": "Q3?", "choices": ["A: a", "B: b", "C: c", "D: d"], "answer": "BC"},
    ]
    seceval_js = cache / "seceval" / "docs" / "javascript" / "questions-data.js"
    seceval_js.parent.mkdir(parents=True)
    seceval_js.write_text(f"const questionsData = {json.dumps(seceval)};")

    data = cache / "cti_bench" / "data"
    _write_tsv(
        data / "cti-mcq.tsv",
        ["URL", "Question", "Option A", "Option B", "Option C", "Option D", "Prompt", "GT"],
        [["u", f"MCQ {i}?", "a", "b", "c", "d", "p", gt] for i, gt in enumerate(["A", "b", "C"])],
    )
    _write_tsv(
        data / "cti-ate.tsv",
        ["URL", "Platform", "Description", "Prompt", "GT"],
        [["u", "Enterprise", f"Report {i}. ", "Which techniques?", gt] for i, gt in enumerate(["T1059", "T1059, T1071", "T1566"])],
    )
    _write_tsv(
        data / "cti-rcm.tsv",
        ["URL", "Description", "Prompt", "GT"],
        [["u", f"CVE {i}. ", "Which CWE?", gt] for i, gt in enumerate(["CWE-79", "CWE-416", "CWE-20"])],
    )
    _write_tsv(
        data / "cti-vsp.tsv",
        ["URL", "Description", "Prompt", "GT"],
        [["u", f"CVE {i}. ", "Which vector?", gt] for i, gt in enumerate([CVSS_CRITICAL, CVSS_LOW, CVSS_CRITICAL])],
    )

    cyberpii = cache / "cyberpii_bench" / "memory01_gold.csv"
    cyberpii.parent.mkdir(parents=True)
    with cyberpii.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "source_text", "target_text"], delimiter=";")
        writer.writeheader()
        writer.writerow({"id": "id_a", "source_text": "Contact Mikel at mikel@example.com", "target_text": "Contact [PERSON] at [EMAIL_ADDRESS]"})
        writer.writerow({"id": "id_none", "source_text": "Nothing sensitive here.", "target_text": "Nothing sensitive here."})
        writer.writerow({"id": "id_Mixed_1", "source_text": "Call 555-123-4567 now", "target_text": "Call [PHONE_NUMBER] now"})


@pytest.fixture
def fake_cache(tmp_path, monkeypatch):
    """A dataset cache holding the fake datasets."""
    cache = tmp_path / "cache"
    _write_fake_datasets(cache)
    fetched: list[tuple[str, bool]] = []

    def fake_git_clone(repo_url, revision, destination, overwrite):
        fetched.append((destination.name, overwrite))
        return destination

    def fake_download(destination, overwrite):
        fetched.append((destination.parent.name, overwrite))
        return destination

    monkeypatch.setattr(adapter_module, "_git_clone", fake_git_clone)
    monkeypatch.setattr(adapter_module, "_download_cyberpii_bench_csv", fake_download)

    return SimpleNamespace(path=cache, fetched=fetched)


@pytest.fixture
def generate(fake_cache, tmp_path):
    """Run the adapter on the fake datasets into an empty directory and return the sorted task IDs."""
    output_dir = tmp_path / "tasks"

    def run(**kwargs) -> list[str]:
        shutil.rmtree(output_dir, ignore_errors=True)
        adapter_module.CAIBenchAdapter(output_dir, dataset_cache_dir=fake_cache.path, **kwargs).run()

        return sorted(p.name for p in output_dir.iterdir()) if output_dir.exists() else []

    run.output_dir = output_dir

    return run
