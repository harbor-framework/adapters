"""Unit tests for SpreadsheetBench 2 verifier invalid-submission, symlink, network, and infra-error boundaries."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import types
import unittest
import zipfile
from pathlib import Path

TEMPLATE_DIR = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "spreadsheetbench_2"
    / "task-template"
)
TEMPLATE_TESTS = TEMPLATE_DIR / "tests"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _write_minimal_chart_xlsx(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as zf:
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


class VisualSubmissionBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stub_judge = types.ModuleType("judge")
        stub_judge.DEFAULT_MODEL = "glm-4.6v"
        stub_judge.DEFAULT_BASE_URL = "https://open.bigmodel.cn/api/paas/v4/"

        class FailingJudge:
            def __init__(self, *args, **kwargs):
                pass

        class _EvalResult:
            def __init__(self, status="error", error="export error", num_charts=0, acc=0.0):
                self.status = status
                self.error = error
                self.num_charts = num_charts
                self.acc = acc

            def to_dict(self):
                return {"status": self.status, "error": self.error, "acc": self.acc}

        class RealisticEvaluator:
            """Mirrors upstream VisualChecklistEvaluator.evaluate_task: invokes _chart_exporter.export_charts
            inside a try/except Exception block before calling the VLM judge."""

            def __init__(self, work_dir, client):
                self.work_dir = Path(work_dir)
                self._chart_exporter = None

            def evaluate_task(self, task):
                xlsx = self.work_dir / f"{task['id']}_output.xlsx"
                if xlsx.is_file() and self._chart_exporter is not None:
                    try:
                        charts_dir = self.work_dir / "charts"
                        charts_dir.mkdir(parents=True, exist_ok=True)
                        exported = self._chart_exporter.export_charts(str(xlsx), prefix="1_chart")
                        if not exported:
                            return _EvalResult(status="error", error="XLSX has no chart objects to export")
                    except Exception as exc:
                        return _EvalResult(status="error", error=f"Chart export failed: {exc}")
                raise ConnectionError("Judge endpoint unreachable")

            def close(self):
                pass

        stub_judge.VlmJudge = FailingJudge
        stub_judge.VisualChecklistEvaluator = RealisticEvaluator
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

    def test_encrypted_zip_entry_scores_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "answer.xlsx"
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr("_rels/.rels", b"<Relationships/>")
            # Set general purpose bit 0 (encrypted) in both local and central directory headers.
            raw = bytearray(p.read_bytes())
            raw[6] |= 0x01
            cd_offset = raw.index(b"PK\x01\x02")
            raw[cd_offset + 8] |= 0x01
            p.write_bytes(bytes(raw))
            reward, details = self.visual.evaluate({"id": "95"}, p, Path(tmp), lambda *a: None)
            self.assertEqual(reward, 0.0)
            self.assertEqual(details["reason"], "Invalid XLSX drawing relationships")

    def test_unsupported_zip_compression_method_scores_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "answer.xlsx"
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr("_rels/.rels", b"<Relationships/>")
            # Mark compression method as 9 (Deflate64, unsupported by Python zipfile -> NotImplementedError).
            raw = bytearray(p.read_bytes())
            raw[8] = 9
            raw[9] = 0
            cd_offset = raw.index(b"PK\x01\x02")
            raw[cd_offset + 10] = 9
            raw[cd_offset + 11] = 0
            p.write_bytes(bytes(raw))
            reward, details = self.visual.evaluate({"id": "95"}, p, Path(tmp), lambda *a: None)
            self.assertEqual(reward, 0.0)
            self.assertEqual(details["reason"], "Invalid XLSX drawing relationships")

    def test_visual_unopenable_workbook_exit_65_scores_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "answer.xlsx"
            _write_minimal_chart_xlsx(p)

            def exit65_office(op, src, dst):
                raise subprocess.CalledProcessError(65, ["office.py"])

            old = os.environ.get("VLM_API_KEY")
            os.environ["VLM_API_KEY"] = "test-key"
            try:
                reward, details = self.visual.evaluate({"id": "95"}, p, Path(tmp), exit65_office)
                self.assertEqual(reward, 0.0)
                self.assertIn("could not open", details["reason"])
            finally:
                if old is None:
                    os.environ.pop("VLM_API_KEY", None)
                else:
                    os.environ["VLM_API_KEY"] = old

    def test_visual_libreoffice_startup_failure_exit_1_propagates_as_infra_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "answer.xlsx"
            _write_minimal_chart_xlsx(p)

            def exit1_office(op, src, dst):
                raise subprocess.CalledProcessError(1, ["office.py"])

            old = os.environ.get("VLM_API_KEY")
            os.environ["VLM_API_KEY"] = "test-key"
            try:
                with self.assertRaises(RuntimeError):
                    self.visual.evaluate({"id": "95"}, p, Path(tmp), exit1_office)
            finally:
                if old is None:
                    os.environ.pop("VLM_API_KEY", None)
                else:
                    os.environ["VLM_API_KEY"] = old

    def test_judge_error_propagates_without_false_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "answer.xlsx"
            _write_minimal_chart_xlsx(p)

            def ok_office(op, src, dst):
                Path(dst).mkdir(parents=True, exist_ok=True)
                (Path(dst) / "chart-001.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")

            old = os.environ.get("VLM_API_KEY")
            os.environ["VLM_API_KEY"] = "test-key"
            try:
                with self.assertRaises(ConnectionError):
                    self.visual.evaluate({"id": "95"}, p, Path(tmp), ok_office)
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


class GradeSymlinkAndTemplatePolicyTests(unittest.TestCase):
    def test_grade_rejects_symlinked_answer_xlsx_and_png_before_resolve(self):
        grade_mod = _load_module("ssb2_grade_under_test", TEMPLATE_TESTS / "grade.py")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            golden = tmp_path / "golden.xlsx"
            golden.write_bytes(b"PK\x03\x04golden")
            out_dir = tmp_path / "output"
            out_dir.mkdir()
            sym_xlsx = out_dir / "answer.xlsx"
            os.symlink(golden, sym_xlsx)
            self.assertEqual(
                grade_mod._check_regular_submission(sym_xlsx),
                "Symlinked submission not allowed",
            )

            # End-to-end subprocess check ensuring grade.py writes 0.0 without calling numeric.evaluate
            logs_dir = tmp_path / "logs"
            stage_tests = tmp_path / "tests"
            stage_tests.mkdir()
            (stage_tests / "grade.py").write_text(
                (TEMPLATE_TESTS / "grade.py").read_text(encoding="utf-8"), encoding="utf-8"
            )
            (stage_tests / "record.json").write_text(
                json.dumps({"id": "01_01", "category": "Debugging"}), encoding="utf-8"
            )
            subprocess.run(
                [
                    sys.executable,
                    str(stage_tests / "grade.py"),
                    "--output",
                    str(sym_xlsx),
                    "--logs",
                    str(logs_dir),
                ],
                check=True,
            )
            self.assertEqual(float((logs_dir / "reward.txt").read_text().strip()), 0.0)
            details = json.loads((logs_dir / "details.json").read_text())
            self.assertIn("Symlinked", details["reason"])

    def test_task_toml_enforces_allowlist_1800s_timeout_and_offline_default_verifier(self):
        cfg = tomllib.loads((TEMPLATE_DIR / "task.toml").read_text(encoding="utf-8"))
        self.assertEqual(cfg["agent"]["timeout_sec"], 1800)
        self.assertEqual(cfg["agent"]["network_mode"], "allowlist")
        for blocked in ("github.com", "huggingface.co", "pypi.org"):
            self.assertNotIn(blocked, cfg["agent"]["allowed_hosts"])
        self.assertEqual(cfg["verifier"]["environment_mode"], "separate")
        self.assertEqual(cfg["verifier"]["network_mode"], "no-network")
        self.assertNotIn("network_mode", cfg["environment"])


class OfficeNonSpreadsheetTests(unittest.TestCase):
    def test_non_spreadsheet_document_raises_document_open_error_and_closes(self):
        # Provide minimal uno stubs so office.py can be unit-tested on the host without UNO.
        class _UnoException(Exception):
            pass

        class _NoConnectException(Exception):
            pass

        class _PropertyValue:
            def __init__(self, name, handle, value, state):
                self.Name = name
                self.Value = value

        closed = {"flag": False}

        class _FakeWriterDoc:
            def supportsService(self, service):
                return service == "com.sun.star.text.TextDocument"

            def close(self, deliver_ownership):
                closed["flag"] = bool(deliver_ownership)

        class _FakeDesktop:
            def loadComponentFromURL(self, *args):
                return _FakeWriterDoc()

        class _FakeResolver:
            def resolve(self, _):
                ctx = types.SimpleNamespace()
                ctx.ServiceManager = types.SimpleNamespace(
                    createInstanceWithContext=lambda name, c: _FakeDesktop()
                )
                return ctx

        class _FakeLocal:
            ServiceManager = types.SimpleNamespace(
                createInstanceWithContext=lambda name, c: _FakeResolver()
            )

        class _FakeProc:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def poll(self):
                return None

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 0

            def kill(self):
                pass

        saved = {}
        fake_modules = {
            "uno": types.SimpleNamespace(
                getComponentContext=lambda: _FakeLocal(),
                systemPathToFileUrl=lambda s: f"file://{s}",
            ),
            "com": types.ModuleType("com"),
            "com.sun": types.ModuleType("com.sun"),
            "com.sun.star": types.ModuleType("com.sun.star"),
            "com.sun.star.beans": types.SimpleNamespace(PropertyValue=_PropertyValue),
            "com.sun.star.connection": types.SimpleNamespace(
                NoConnectException=_NoConnectException
            ),
            "com.sun.star.document": types.ModuleType("com.sun.star.document"),
            "com.sun.star.document.MacroExecMode": types.SimpleNamespace(NEVER_EXECUTE=0),
            "com.sun.star.document.UpdateDocMode": types.SimpleNamespace(NO_UPDATE=0),
            "com.sun.star.uno": types.SimpleNamespace(Exception=_UnoException),
        }
        for name, mod in fake_modules.items():
            saved[name] = sys.modules.get(name)
            sys.modules[name] = mod

        try:
            office_mod = _load_module(
                "ssb2_office_under_test", TEMPLATE_DIR / "environment" / "office.py"
            )
            orig_popen = office_mod.subprocess.Popen
            office_mod.subprocess.Popen = lambda *a, **kw: _FakeProc()
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    src = Path(tmp) / "answer.xlsx"
                    dst = Path(tmp) / "out.xlsx"
                    src.write_bytes(b"fake docx/odt bytes")
                    with self.assertRaises(office_mod.DocumentOpenError):
                        office_mod.process("recalc", src, dst)
                    self.assertTrue(closed["flag"])
                    self.assertEqual(office_mod.EXIT_CANNOT_OPEN, 65)
            finally:
                office_mod.subprocess.Popen = orig_popen
        finally:
            for name, prev in saved.items():
                if prev is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = prev


if __name__ == "__main__":
    unittest.main()
