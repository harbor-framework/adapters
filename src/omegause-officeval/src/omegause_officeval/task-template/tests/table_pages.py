"""Locate each top-level Writer table's start and end with the layout cursor."""

import json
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


def normalized(texts):
    return "".join("".join(text.split()) for text in texts)


def table_edges(doc, signature):
    matches = []
    for table in doc.TextTables:
        names = table.getCellNames()
        cells = [table.getCellByName(name) for name in names]
        if normalized(cell.String for cell in cells) == normalized(signature):
            matches.append((cells[0].Start, cells[-1].End))
    if len(matches) != 1:
        raise ValueError("Cannot identify the floating table by its cell contents")
    return matches[0]


def pages(source, prefix, signatures):
    with tempfile.TemporaryDirectory() as tmp:
        pipe = "pipe,name=tables" + uuid.uuid4().hex + ";urp;"
        with subprocess.Popen(
            [
                "soffice",
                "--headless",
                f"-env:UserInstallation={Path(tmp).as_uri()}",
                f"--accept={pipe}StarOffice.ServiceManager",
            ],
            stdout=subprocess.DEVNULL,
        ) as server:
            try:
                local = uno.getComponentContext()
                resolver = local.ServiceManager.createInstanceWithContext(
                    "com.sun.star.bridge.UnoUrlResolver", local
                )
                for _ in range(200):
                    try:
                        ctx = resolver.resolve(f"uno:{pipe}StarOffice.ComponentContext")
                        break
                    except NoConnectException:
                        time.sleep(0.1)
                else:
                    raise TimeoutError("Writer did not start")
                desktop = ctx.ServiceManager.createInstanceWithContext(
                    "com.sun.star.frame.Desktop", ctx
                )
                doc = desktop.loadComponentFromURL(
                    Path(source).resolve().as_uri(),
                    "_blank",
                    0,
                    (
                        PropertyValue("Hidden", 0, True, 0),
                        PropertyValue("MacroExecutionMode", 0, NEVER_EXECUTE, 0),
                        PropertyValue("UpdateDocMode", 0, NO_UPDATE, 0),
                    ),
                )
                if doc is None:
                    raise ValueError("Writer could not open the submitted document")
                try:
                    cursor = doc.CurrentController.ViewCursor
                    spans = []
                    for index, signature in enumerate(signatures):
                        names = [f"{prefix}{index}{edge}" for edge in ("s", "e")]
                        if all(doc.Bookmarks.hasByName(name) for name in names):
                            edges = [doc.Bookmarks.getByName(name).Anchor for name in names]
                        else:
                            # Writer drops bookmarks on importing certain floating tables.
                            edges = table_edges(doc, signature)
                        edge_pages = []
                        for edge in edges:
                            cursor.gotoRange(edge, False)
                            edge_pages.append(cursor.getPage())
                        spans.append(edge_pages)
                    return spans
                finally:
                    doc.close(True)
            finally:
                server.terminate()


if __name__ == "__main__":
    print(json.dumps(pages(sys.argv[1], sys.argv[2], json.loads(Path(sys.argv[3]).read_text()))))
