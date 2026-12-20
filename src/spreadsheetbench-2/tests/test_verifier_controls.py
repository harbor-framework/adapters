"""Unit tests for SpreadsheetBench 2 verifier invalid-submission and infra-error boundaries."""

import importlib.util
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path

TEMPLATE_TESTS = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "spreadsheetbench_2"
    / "task-template"
    / "tests"
)


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class VisualSubmissionBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stub_judge = types.ModuleType("judge")
        stub_judge.DEFAULT_MODEL = "glm-4.6v"
        stub_judge.DEFAULT_BASE_URL = "https://open.bigmodel.cn/api/paas/v4/"

        class FailingJudge:
            def __init__(self, *args, **kwargs):
                pass

        class FailingEvaluator:
            def __init__(self, *args, **kwargs):
                self._chart_exporter = None

            def evaluate_task(self, task):
                raise ConnectionError("Judge endpoint unreachable")

            def close(self):
                pass

        stub_judge.VlmJudge = FailingJudge
        stub_judge.VisualChecklistEvaluator = FailingEvaluator
        stub_judge.normalize_task = lambda rec: rec
        sys.modules["judge"] = stub_judge
        cls.visual = _load_module("ssb2_visual_under_test", TEMPLATE_TESTS / "visual.py")

    def test_non_zip_scores_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "answer.xlsx"
            p.write_text("not a zip archive", encoding="utf-8")
            reward, details = self.visual.evaluate({"id": "95"}, p, Path(tmp), lambda *a: None)
            self.assertEqual(reward, 0.0)
            self.assertEqual(details["reason"], "Invalid XLSX")

    def test_malformed_relationship_xml_scores_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "answer.xlsx"
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr("_rels/.rels", "<Relationships><Relationship broken")
            reward, details = self.visual.evaluate({"id": "95"}, p, Path(tmp), lambda *a: None)
            self.assertEqual(reward, 0.0)
            self.assertEqual(details["reason"], "Invalid XLSX drawing relationships")

    def test_unknown_xml_encoding_scores_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "answer.xlsx"
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr(
                    "_rels/.rels",
                    b'<?xml version="1.0" encoding="unknown-encoding-xyz"?><Relationships/>',
                )
            reward, details = self.visual.evaluate({"id": "95"}, p, Path(tmp), lambda *a: None)
            self.assertEqual(reward, 0.0)
            self.assertEqual(details["reason"], "Invalid XLSX drawing relationships")

    def test_judge_error_propagates_without_false_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "answer.xlsx"
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr(
                    "_rels/.rels",
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                    "</Relationships>",
                )
                zf.writestr(
                    "xl/workbook.xml",
                    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                    '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>',
                )
                zf.writestr(
                    "xl/_rels/workbook.xml.rels",
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                    "</Relationships>",
                )
                zf.writestr(
                    "xl/worksheets/sheet1.xml",
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                    '<drawing r:id="rId1"/></worksheet>',
                )
                zf.writestr(
                    "xl/worksheets/_rels/sheet1.xml.rels",
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/>'
                    "</Relationships>",
                )
                zf.writestr(
                    "xl/drawings/drawing1.xml",
                    '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
                    'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                    '<c:chart r:id="rId1"/></xdr:wsDr>',
                )
                zf.writestr(
                    "xl/drawings/_rels/drawing1.xml.rels",
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart" Target="../charts/chart1.xml"/>'
                    "</Relationships>",
                )
                zf.writestr("xl/charts/chart1.xml", "<c:chartSpace/>")
            import os

            old = os.environ.get("VLM_API_KEY")
            os.environ["VLM_API_KEY"] = "test-key"
            try:
                with self.assertRaises(ConnectionError):
                    self.visual.evaluate({"id": "95"}, p, Path(tmp), lambda *a: None)
            finally:
                if old is None:
                    os.environ.pop("VLM_API_KEY", None)
                else:
                    os.environ["VLM_API_KEY"] = old


class NumericOfficeErrorBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stub_eval = types.ModuleType("evaluation")
        stub_eval.process_single_item = lambda *a, **kw: ({"accuracy": 1.0}, [])
        sys.modules["evaluation"] = stub_eval
        cls.numeric = _load_module("ssb2_numeric_under_test", TEMPLATE_TESTS / "numeric.py")

    def test_unopenable_submitted_workbook_scores_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sub = tmp_path / "answer.xlsx"
            with zipfile.ZipFile(sub, "w") as zf:
                zf.writestr("dummy.txt", "corrupt workbook")

            def fake_office(op, src, dst):
                if Path(src) == sub:
                    raise subprocess.CalledProcessError(65, ["office.py"])
                Path(dst).write_bytes(b"ok")

            record = {
                "id": "01_01",
                "category": "Debugging",
                "spreadsheet_path": "in.xlsx",
                "golden_response_path": "gold.xlsx",
            }
            reward, details = self.numeric.evaluate(record, sub, tmp_path, fake_office)
            self.assertEqual(reward, 0.0)
            self.assertIn("could not open", details["reason"])

    def test_libreoffice_startup_failure_propagates(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sub = tmp_path / "answer.xlsx"
            with zipfile.ZipFile(sub, "w") as zf:
                zf.writestr("dummy.txt", "valid zip")

            def fake_office(op, src, dst):
                if Path(src) == sub:
                    raise subprocess.CalledProcessError(1, ["office.py"])
                Path(dst).write_bytes(b"ok")

            record = {
                "id": "01_01",
                "category": "Debugging",
                "spreadsheet_path": "in.xlsx",
                "golden_response_path": "gold.xlsx",
            }
            with self.assertRaises(subprocess.CalledProcessError):
                self.numeric.evaluate(record, sub, tmp_path, fake_office)


if __name__ == "__main__":
    unittest.main()
