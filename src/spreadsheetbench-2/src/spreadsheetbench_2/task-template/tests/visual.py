import os
import posixpath
import shutil
import subprocess
import zipfile
import zlib
from xml.etree import ElementTree as ET

import judge


def linked_parts(archive, part, element):
    """Follow only relationships actually used by the workbook, sheet or drawing."""
    root = ET.fromstring(archive.read(part))
    ids = [
        value
        for node in root.iter()
        if node.tag.rsplit("}", 1)[-1] == element
        for key, value in node.attrib.items()
        if key.endswith("}id")
    ]
    if not ids:
        return []
    directory, name = posixpath.split(part)
    rels = ET.fromstring(archive.read(posixpath.join(directory, "_rels", name + ".rels")))
    targets = {
        r.attrib["Id"]: posixpath.normpath(posixpath.join(directory, r.attrib["Target"])).lstrip(
            "/"
        )
        for r in rels
        if r.get("TargetMode") != "External"
    }
    return [targets[id_] for id_ in ids]


def chart_parts(path):
    with zipfile.ZipFile(path) as archive:
        workbook = next(
            rel.attrib["Target"].lstrip("/")
            for rel in ET.fromstring(archive.read("_rels/.rels"))
            if rel.attrib["Type"].endswith("/officeDocument")
        )
        parts = []
        for sheet in linked_parts(archive, workbook, "sheet"):
            for drawing in linked_parts(archive, sheet, "drawing"):
                for chart in linked_parts(archive, drawing, "chart"):
                    archive.getinfo(chart)
                    parts.append(chart)
        return workbook, parts


def attached_chart_count(path):
    return len(chart_parts(path)[1])


def fallback_sunburst(path, destination):
    from chartex import render_sunburst

    workbook, parts = chart_parts(path)
    if len(parts) != 1:
        raise ValueError("Sunburst fallback expects one chart")
    render_sunburst(path, workbook, parts[0], destination)


class LinuxExporter:
    def __init__(self, workdir, office, expected, allow_sunburst):
        self.expected = expected
        self.workdir = workdir
        self.office = office
        self.allow_sunburst = allow_sunburst
        self.renderer = "libreoffice"
        self.invalid_reason = None

    def export_charts(self, xlsx_path, prefix):
        try:
            self.office("charts", xlsx_path, self.workdir)
        except subprocess.CalledProcessError as exc:
            if exc.returncode == 65:
                self.invalid_reason = "LibreOffice could not open the submitted workbook"
                return []
            raise
        charts = [str(p) for p in sorted(self.workdir.glob("chart-*.png")) if p.stat().st_size]
        if self.allow_sunburst and not charts and self.expected == 1:
            target = self.workdir / "chart-001.png"
            try:
                fallback_sunburst(xlsx_path, target)
            except (
                zipfile.BadZipFile,
                zlib.error,
                EOFError,
                ET.ParseError,
                LookupError,
                ValueError,
                KeyError,
                StopIteration,
            ):
                self.invalid_reason = "Invalid XLSX chart data"
                return []
            self.renderer = "ooxml-sunburst"
            charts = [str(target)]
        if len(charts) != self.expected:
            raise RuntimeError(f"LibreOffice rendered {len(charts)} of {self.expected} chart parts")
        return charts

    def close(self):
        pass  # Each export uses a short-lived LibreOffice process.

    def export_all_charts_stitched(self, *args):
        raise RuntimeError("LibreOffice rendered fewer charts than the workbook declares")


def evaluate(record, output, tmp, office, backend="portable"):
    chart_count = 0
    if output.suffix == ".png":
        from PIL import Image, UnidentifiedImageError

        try:
            with Image.open(output) as picture:
                if picture.format != "PNG":
                    return 0.0, {"reason": "Invalid PNG"}
                picture.verify()
        except (UnidentifiedImageError, OSError, SyntaxError):
            return 0.0, {"reason": "Invalid PNG"}
    else:
        if not zipfile.is_zipfile(output):
            return 0.0, {"reason": "Invalid XLSX"}
        try:
            chart_count = attached_chart_count(output)
        except (
            zipfile.BadZipFile,
            zlib.error,
            EOFError,
            ET.ParseError,
            LookupError,
            ValueError,
            KeyError,
            StopIteration,
        ):
            return 0.0, {"reason": "Invalid XLSX drawing relationships"}
        if not chart_count:
            return 0.0, {"reason": "No native chart in the submitted workbook"}
    model = os.getenv("VLM_MODEL") or judge.DEFAULT_MODEL
    base_url = os.getenv("VLM_BASE_URL") or judge.DEFAULT_BASE_URL
    client = judge.VlmJudge(os.environ["VLM_API_KEY"], base_url, model)
    evaluator = judge.VisualChecklistEvaluator(str(tmp), client)
    exporter = None
    if backend != "excel":
        exporter = LinuxExporter(tmp / "charts", office, chart_count, backend == "portable")
        evaluator._chart_exporter = exporter
    shutil.copyfile(output, tmp / f"{record['id']}_output{output.suffix}")
    try:
        result = evaluator.evaluate_task(judge.normalize_task(record))
    finally:
        evaluator.close()
    if exporter is not None and exporter.invalid_reason is not None:
        return 0.0, {"reason": exporter.invalid_reason}
    if result.status != "success" or result.num_charts < chart_count:
        raise RuntimeError(result.error or "Incomplete chart rendering")
    renderer = (
        "submitted-png"
        if output.suffix == ".png"
        else (exporter.renderer if exporter is not None else "upstream-com")
    )
    return float(result.acc), {**result.to_dict(), "judge_model": model, "renderer": renderer}
