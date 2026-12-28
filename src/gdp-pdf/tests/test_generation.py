"""Generation-time checks: rubric counts and failed PDF downloads."""

import pytest

from gdp_pdf.adapter import MAX_RUBRIC_POINTS, GdpPdfAdapter, GdpPdfTask, _check_rubric_counts


def task(task_id, points):
    rubrics = [{"id": f"r{i}", "criterion": f"Point {i}."} for i in range(1, points + 1)]
    return GdpPdfTask(task_id, "HR", "What is X?", f"{task_id}.pdf", rubrics)


def test_rubric_counts_in_range_pass():
    _check_rubric_counts([task("a", 1), task("b", 11), task("c", MAX_RUBRIC_POINTS)])


@pytest.mark.parametrize("points", [0, MAX_RUBRIC_POINTS + 1])
def test_rubric_count_out_of_range_stops_generation(points):
    with pytest.raises(RuntimeError, match=r"bad \(" + str(points) + r"\)"):
        _check_rubric_counts([task("ok", 5), task("bad", points)])


def test_failed_pdf_download_leaves_no_task_dir(tmp_path, monkeypatch):
    def fail(self, filename):
        raise RuntimeError(f"Could not download {filename}")

    monkeypatch.setattr(GdpPdfAdapter, "_download", fail)
    adapter = GdpPdfAdapter(tmp_path)
    with pytest.raises(RuntimeError):
        adapter.generate_task(task("t1", 3), "hr-01", "X is 5.")
    assert not (tmp_path / "hr-01").exists()


def test_failed_pdf_download_keeps_the_old_task_on_overwrite(tmp_path, monkeypatch):
    old = tmp_path / "hr-01"
    old.mkdir()
    (old / "instruction.md").write_text("old task\n")

    def fail(self, filename):
        raise RuntimeError(f"Could not download {filename}")

    monkeypatch.setattr(GdpPdfAdapter, "_download", fail)
    with pytest.raises(RuntimeError):
        GdpPdfAdapter(tmp_path, overwrite=True).generate_task(task("t1", 3), "hr-01", "X is 5.")
    assert (old / "instruction.md").read_text() == "old task\n"


def test_generated_task_has_pdf_rubric_and_answer(tmp_path, monkeypatch):
    pdf = tmp_path / "source.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake\n")
    monkeypatch.setattr(GdpPdfAdapter, "_download", lambda self, filename: pdf)
    out = tmp_path / "out"
    GdpPdfAdapter(out).generate_task(task("t1", 3), "hr-01", "X is 5.")
    task_dir = out / "hr-01"
    assert (task_dir / "environment" / "document.pdf").read_bytes() == pdf.read_bytes()
    assert (task_dir / "solution" / "answer.md").read_text() == "X is 5."
    assert '"id": "r3"' in (task_dir / "tests" / "rubric.json").read_text()
    assert not list(task_dir.rglob("__pycache__"))


def _offline_run(tmp_path, monkeypatch, task_ids):
    tasks = [task("t1", 3), task("t2", 3)]
    monkeypatch.setattr(GdpPdfAdapter, "load_tasks", lambda self: tasks)
    written = []
    monkeypatch.setattr(GdpPdfAdapter, "generate_task", lambda self, t, name, answer: written.append(name) or True)
    monkeypatch.setattr(GdpPdfAdapter, "_oracle_answer", lambda self, t, name: None)
    GdpPdfAdapter(tmp_path, task_ids=task_ids).run()
    return written


def test_unknown_task_id_is_an_error(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="bogus-99"):
        _offline_run(tmp_path, monkeypatch, ["hr-01", "bogus-99"])


def test_known_task_ids_select_tasks(tmp_path, monkeypatch):
    assert _offline_run(tmp_path, monkeypatch, ["hr-02"]) == ["hr-02"]
