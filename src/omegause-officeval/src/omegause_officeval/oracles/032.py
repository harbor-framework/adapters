"""Edit the source resume's PDF text and preserve its vector layout."""

from io import BytesIO
from pathlib import Path
import re
import sys
from subprocess import run
from tempfile import TemporaryDirectory

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ByteStringObject, FloatObject, NumberObject
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Pt
from reportlab.pdfgen.canvas import Canvas


KEEP = "和模型推理接口联调。"
DROP = "项目内容聚焦设备运行状态识别与远程诊断，未保留原始业务数据"
FONT = "Noto Serif CJK SC"
INSERTIONS = (
    (282.5, "2022年1-2月在社区做抗击疫情先进志愿者。"),
    (266, "2023年7-9月在山底村做志愿者。"),
    (169, "2021年11月-2023年9月参加青年马克思主义者培养工程，培训合格。"),
)


def matching_operation(ops, operator, x, y):
    return next(
        i
        for i, (args, op) in enumerate(ops)
        if op == operator and tuple(args[:2]) == (x, y)
    )


def replace_practice_text(ops, fonts):
    maps = {}
    for name, f in fonts.items():
        cmap = f["/ToUnicode"].get_data()
        maps[name] = {
            bytes.fromhex(code.decode())[0]: bytes.fromhex(char.decode()).decode(
                "utf-16-be"
            )
            for code, char in re.findall(
                rb"^<([0-9a-fA-F]{2})>\s+<([0-9a-fA-F]{4,})>\s*$", cmap, re.M
            )
        }
    idx = matching_operation(ops, b"TD", 205, 407.5)
    end = next(i for i in range(idx, len(ops)) if ops[i][1] == b"ET")
    orphan = matching_operation(ops, b"TD", 205, 394)
    assert ops[orphan - 2][1] == b"BT" and ops[orphan + 2][1] == b"ET"
    assert maps[ops[orphan - 1][0][0]][ops[orphan + 1][0][0].original_bytes[0]] == "。"
    font = ops[idx - 1][0][0]
    captured = ""
    retained = []
    for args, op in ops[idx + 1 : end]:
        if op == b"Tf":
            font = args[0]
            if len(captured) < len(KEEP):
                retained.append((args, op))
        elif op == b"Tj":
            encoded = args[0].original_bytes
            room = max(0, len(KEEP) - len(captured))
            if room:
                retained.append(([ByteStringObject(encoded[:room])], op))
            captured += "".join(maps[font][byte] for byte in encoded)
    assert captured == KEEP + DROP
    ops[orphan - 2 : orphan + 3] = []
    ops[idx + 1 : end] = retained


def translate_section(ops, start, end, offset):
    assert start < end
    shift = (
        [
            NumberObject(1),
            NumberObject(0),
            NumberObject(0),
            NumberObject(1),
            NumberObject(0),
            FloatObject(offset),
        ],
        b"cm",
    )
    ops[start:end] = [([], b"q"), shift, *ops[start:end], ([], b"Q")]


def make_insertions(width, height):
    art = BytesIO()
    layer = Canvas(art, pagesize=(width, height))
    layer.setFillColor("#235D5B")
    layer.roundRect(205, 298.5, 355.2756, 18, 6, stroke=0, fill=1)
    layer.setFillColor("#D4A557")
    layer.roundRect(211, 301.5, 4, 12, 2, stroke=0, fill=1)
    for baseline, _ in INSERTIONS:
        layer.circle(207.8, baseline + 4, 2.4, stroke=0, fill=1)
    layer.save()
    art.seek(0)
    return PdfReader(art)


def add_text_layer(page, width, height):
    presentation = Presentation()
    presentation.slide_width = Pt(width)
    presentation.slide_height = Pt(height)
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])

    def placed_text(text, x, baseline, size, color, bold=False):
        box = slide.shapes.add_textbox(
            Pt(x), Pt(height - baseline - size * 1.06), Pt(340), Pt(18)
        )
        frame = box.text_frame
        frame.word_wrap = False
        frame.margin_left = frame.margin_right = frame.margin_top = (
            frame.margin_bottom
        ) = 0
        para = frame.paragraphs[0]
        para.space_before = para.space_after = Pt(0)
        para.line_spacing = 1.0
        para.alignment = PP_ALIGN.LEFT
        r = para.add_run()
        r.text = text
        r.font.name = FONT
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = RGBColor.from_string(color)
        properties = r._r.get_or_add_rPr()
        etree.SubElement(properties, qn("a:ea")).set("typeface", FONT)

    placed_text("志愿服务", 222, 303, 10.5, "FFFFFF", bold=True)
    for baseline, text in INSERTIONS:
        placed_text(text, 217, baseline, 9, "2F3333")
    with TemporaryDirectory() as directory:
        staging = Path(directory)
        pptx = staging / "text.pptx"
        presentation.save(pptx)
        run(
            [
                "soffice",
                f"-env:UserInstallation={(staging / 'profile').as_uri()}",
                "--headless",
                "--convert-to",
                "pdf:impress_pdf_Export",
                "--outdir",
                directory,
                str(pptx),
            ],
            check=True,
            capture_output=True,
            timeout=90,
        )
        overlay = PdfWriter(clone_from=staging / "text.pdf")
        overlay_page = overlay.pages[0]
        content = overlay_page.get_contents()
        ops = content.operations
        paint = next(i for i, (_, op) in enumerate(ops) if op == b"rg")
        start_text = next(i for i in range(paint + 1, len(ops)) if ops[i][1] == b"q")
        assert ops[paint][0] == [1, 1, 1]
        assert all(
            op in (b"m", b"l", b"h", b"f*") for _, op in ops[paint + 1 : start_text]
        )
        del ops[paint:start_text]  # Discard only the page-sized white background.
        for x, baseline in [(222, 303), *((217, y) for y, _ in INSERTIONS)]:
            text_origins = [
                args for args, op in ops if op == b"Td" and abs(args[1] - baseline) < 2
            ]
            if not text_origins:
                raise ValueError(f"No exported text at baseline {baseline}")
            shift = x - min(args[0] for args in text_origins)
            for args in text_origins:
                args[0] = FloatObject(args[0] + shift)
        content.operations = ops
        overlay_page.replace_contents(content)
        page.merge_page(overlay_page)


def solve(source, destination):
    writer = PdfWriter(clone_from=source)
    (page,) = writer.pages
    content = page.get_contents()
    ops = list(content.operations)
    replace_practice_text(ops, page["/Resources"]["/Font"])
    # Keep each application label visually distinct from its value in both columns.
    for x in (263, 440.6378):
        for y in (708, 684):
            pos = matching_operation(ops, b"TD", x, y)
            ops[pos][0][0] = FloatObject(x + 9)
    skills = matching_operation(ops, b"m", 211, 298.5) - 1
    plan = matching_operation(ops, b"m", 211, 210) - 1
    footer = matching_operation(ops, b"re", 175, 0) - 1
    translate_section(ops, plan, footer, -74)
    translate_section(ops, skills, plan, -64)
    content.operations = ops
    page.replace_contents(content)
    overlay = make_insertions(float(page.mediabox.width), float(page.mediabox.height))
    page.merge_page(overlay.pages[0])
    add_text_layer(page, float(page.mediabox.width), float(page.mediabox.height))
    with destination.open("wb") as stream:
        writer.write(stream)


if __name__ == "__main__":
    input_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/workspace/input")
    output_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/workspace/output")
    (document,) = input_dir.glob("*.pdf")
    output_dir.mkdir(parents=True, exist_ok=True)
    solve(document, output_dir / document.name)
