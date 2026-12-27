"""Use an isolated LibreOffice instance. Run with the Python that provides UNO."""

import argparse
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import uno
from com.sun.star.beans import PropertyValue
from com.sun.star.connection import NoConnectException
from com.sun.star.document.MacroExecMode import NEVER_EXECUTE
from com.sun.star.document.UpdateDocMode import NO_UPDATE
from com.sun.star.uno import Exception as UnoException


UNO_STARTUP_TIMEOUT_SECONDS = 60
EXIT_CANNOT_OPEN = 65


class DocumentOpenError(Exception):
    """Raised after LibreOffice starts when it cannot open the target workbook."""


def prop(name, value):
    return PropertyValue(name, 0, value, 0)


def url(path):
    return uno.systemPathToFileUrl(str(path.resolve()))


def charts(doc, ctx, destination):
    destination.mkdir(parents=True, exist_ok=True)
    count = 0
    for sheet in doc.Sheets:
        for shape in sheet.DrawPage:
            model = getattr(shape, "Model", None)
            if model is None or not model.supportsService("com.sun.star.chart2.ChartDocument"):
                continue
            count += 1
            target = destination / f"chart-{count:03}.png"
            service = ctx.ServiceManager.createInstanceWithContext(
                "com.sun.star.drawing.GraphicExportFilter", ctx
            )
            service.setSourceDocument(shape)
            if not service.filter((prop("URL", url(target)), prop("MediaType", "image/png"))):
                raise RuntimeError(f"Failed to export chart {count}")


def process(operation, source, destination):
    with tempfile.TemporaryDirectory() as tmp:
        pipe = f"ssb{uuid.uuid4().hex}"
        address = f"pipe,name={pipe};urp;"
        command = [
            "soffice",
            "--headless",
            "--norestore",
            "--nofirststartwizard",
            f"-env:UserInstallation={Path(tmp).as_uri()}",
            f"--accept={address}StarOffice.ServiceManager",
        ]
        with subprocess.Popen(command, stdout=subprocess.DEVNULL) as server:
            try:
                local = uno.getComponentContext()
                resolver = local.ServiceManager.createInstanceWithContext(
                    "com.sun.star.bridge.UnoUrlResolver", local
                )
                deadline = time.monotonic() + UNO_STARTUP_TIMEOUT_SECONDS
                while True:
                    try:
                        ctx = resolver.resolve(f"uno:{address}StarOffice.ComponentContext")
                        break
                    except NoConnectException:
                        if server.poll() is not None:
                            raise RuntimeError("LibreOffice exited before accepting connections")
                        if time.monotonic() >= deadline:
                            raise TimeoutError("LibreOffice UNO did not start")
                        time.sleep(0.1)
                desktop = ctx.ServiceManager.createInstanceWithContext(
                    "com.sun.star.frame.Desktop", ctx
                )
                try:
                    doc = desktop.loadComponentFromURL(
                        url(source),
                        "_blank",
                        0,
                        (
                            prop("ReadOnly", True),
                            prop("MacroExecutionMode", NEVER_EXECUTE),
                            prop("UpdateDocMode", NO_UPDATE),
                        ),
                    )
                except UnoException as exc:
                    raise DocumentOpenError(f"LibreOffice could not open {source}: {exc}") from exc
                if doc is None:
                    raise DocumentOpenError(f"LibreOffice could not open {source}")
                try:
                    if not doc.supportsService("com.sun.star.sheet.SpreadsheetDocument"):
                        raise DocumentOpenError(
                            f"LibreOffice did not open {source} as a spreadsheet"
                        )
                    doc.IsIterationEnabled = True
                    doc.IterationCount = 100
                    doc.IterationEpsilon = 0.0001
                    doc.calculateAll()
                    if operation == "charts":
                        charts(doc, ctx, destination)
                    else:
                        doc.storeToURL(
                            url(destination), (prop("FilterName", "Calc MS Excel 2007 XML"),)
                        )
                finally:
                    doc.close(True)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    server.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("recalc", "charts"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        process(args.operation, args.source, args.destination)
    except DocumentOpenError as exc:
        sys.stderr.write(f"{exc}\n")
        raise SystemExit(EXIT_CANNOT_OPEN)
