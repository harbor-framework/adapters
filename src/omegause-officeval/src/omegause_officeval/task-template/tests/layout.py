"""Linux replacements for the six verifier-specific layout probes."""

import json
import subprocess
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from lxml import etree


def bookmark_tables(source, target, prefix):
    """Mark real OOXML table edges without adding any visible characters."""
    word = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with ZipFile(source) as original, ZipFile(target, "w") as marked:
        for member in original.infolist():
            data = original.read(member)
            if member.filename == "word/document.xml":
                root = etree.fromstring(data)
                tables = root.findall(f"{word}body/{word}tbl")
                bookmark_id = max(
                    (int(b.get(word + "id")) for b in root.iter(word + "bookmarkStart")), default=-1
                )
                signatures = []
                for i, table in enumerate(tables):
                    cells = [
                        cell
                        for row in table.findall(word + "tr")
                        for cell in row.findall(word + "tc")
                    ]
                    signatures.append(
                        [
                            "".join(text.text or "" for text in cell.iter(word + "t"))
                            for cell in cells
                        ]
                    )
                    paras = list(table.iter(word + "p"))
                    for edge, para in (("s", paras[0]), ("e", paras[-1])):
                        bookmark_id += 1
                        begin = etree.Element(
                            word + "bookmarkStart",
                            {word + "id": str(bookmark_id), word + "name": f"{prefix}{i}{edge}"},
                        )
                        end = etree.Element(word + "bookmarkEnd", {word + "id": str(bookmark_id)})
                        at = int(para.find(word + "pPr") is not None) if edge == "s" else len(para)
                        para.insert(at, begin)
                        para.insert(at + 1, end)
                data = etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
            marked.writestr(member, data)
    return signatures


@contextmanager
def libreoffice_layout(number, module):
    errors = []
    with ExitStack() as stack:
        session = Path(stack.enter_context(TemporaryDirectory()))

        def pdf(source, directory):
            path = Path(source).resolve()
            out = Path(directory) / (path.stem + ".pdf")
            try:
                subprocess.run(
                    [
                        "soffice",
                        "--headless",
                        f"-env:UserInstallation={(session / 'profile').as_uri()}",
                        "--convert-to",
                        "pdf:writer_pdf_Export",
                        "--outdir",
                        directory,
                        path,
                    ],
                    check=True,
                    timeout=120,
                    capture_output=True,
                )
                if not out.is_file() or out.stat().st_size == 0:
                    raise RuntimeError(f"LibreOffice did not render {path.name}")
                return str(out)
            except Exception as exc:
                errors.append(str(exc))
                raise

        def table_pages(source):
            try:
                script = Path(__file__).with_name("table_pages.py")
                marked = session / "marked.docx"
                prefix = "ov" + uuid4().hex[:12]
                signatures = bookmark_tables(source, marked, prefix)
                schema = session / "tables.json"
                schema.write_text(json.dumps(signatures))
                result = subprocess.run(
                    ["/usr/bin/python3", script, marked, prefix, schema],
                    capture_output=True,
                    check=True,
                    timeout=120,
                    text=True,
                )
                spans = json.loads(result.stdout)
                if len(spans) != len(signatures):
                    raise ValueError("LibreOffice and OOXML table counts differ")
                return spans
            except Exception as exc:
                errors.append(
                    exc.stderr if isinstance(exc, subprocess.CalledProcessError) else str(exc)
                )
                raise

        if number == "025":
            stack.enter_context(patch.object(module, "_table_pages_by_word", table_pages))
        elif number == "021":
            stack.enter_context(
                patch.object(module, "_render_to_pdf", lambda source: (pdf(source, session), ""))
            )
        else:
            stack.enter_context(patch.object(module, "_render_to_pdf", pdf))
            if number == "039":
                # The upstream compatibility layer provides PDF text and rectangles.
                # Its layout fallback also needs the top coordinate of text matches.
                def search_for(page, text):
                    return [
                        module.fitz.Rect(hit["x0"], hit["top"], hit["x1"], hit["bottom"])
                        for hit in page._plumber().search(text, regex=False)
                    ]

                if not hasattr(module.fitz.Page, "search_for"):
                    stack.enter_context(
                        patch.object(module.fitz.Page, "search_for", search_for, create=True)
                    )
                stack.enter_context(
                    patch.object(module, "_probe_layout", module._probe_layout_via_pdf)
                )
        yield
        if errors:
            raise RuntimeError("Layout renderer failed: " + ", ".join(errors))
