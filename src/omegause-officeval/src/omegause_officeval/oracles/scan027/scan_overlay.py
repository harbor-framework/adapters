"""Add a searchable Unicode layer without changing the scan pixels."""

from io import BytesIO
import json
from pathlib import Path
import sys

from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.pdfbase.pdfmetrics import getFont, registerFont, stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas


def heading_center(image, bounds, page_width):
    x, y, w, h = bounds
    iw, ih = image.size
    left = max(0, int((x - .007) * iw))
    top = max(0, int((y - .002) * ih))
    right = min(iw, round((x + w + .007) * iw))
    bottom = min(ih, round((y + h + .002) * ih))
    ink = image.crop((left, top, right, bottom)).point(lambda value: 255 if value < 180 else 0).getbbox()
    if not ink:
        raise ValueError("The title position does not align with text in the scan")
    return (left + (ink[0] + ink[2]) / 2) * page_width / iw


def compose(raster_file, transcript_file, assets, output):
    raster = PdfReader(raster_file)
    pages = json.loads(transcript_file.read_text(encoding="utf-8"))
    regular, bold = "ScanSerif-Regular", "ScanSerif-Bold"
    for name in (regular, bold):
        registerFont(TTFont(name, str(assets / f"{name}.ttf")))
    draft = BytesIO()
    first = raster.pages[0].mediabox
    canvas = Canvas(draft, pagesize=(float(first.width), float(first.height)),
                    pageCompression=True, invariant=True)
    for page, lines in zip(raster.pages, pages, strict=True):
        width, height = float(page.mediabox.width), float(page.mediabox.height)
        canvas.setPageSize((width, height))
        page_image = None
        for line in lines:
            phrase = line["text"]
            style = line["style"]
            x, y, w, h = line["box"]
            font = bold if style in ("title", "section") else regular
            face = getFont(font).face
            unit_width = stringWidth(phrase, font, 1)
            size = min(h * height * 1000 / (face.ascent - face.descent), w * width / unit_width)
            if style == "title":
                if page_image is None:
                    with Image.open(BytesIO(page.images[0].data)) as scan:
                        page_image = scan.convert("L")
                left = heading_center(page_image, line["box"], width) - size * unit_width / 2
            else:
                size = min(size, 11.5 if style == "small" else 12.1)
                left = x * width
            text = canvas.beginText(left, (1 - y) * height - size * face.ascent / 1000)
            text.setFont(font, size)
            text.setTextRenderMode(3)
            text.textOut(phrase)
            canvas.drawText(text)
        canvas.showPage()
    canvas.save()
    overlay = PdfReader(draft)
    writer = PdfWriter(clone_from=raster)
    for page, additions in zip(writer.pages, overlay.pages, strict=True):
        page.merge_page(additions)
    writer.write(output)


if __name__ == "__main__":
    compose(*map(Path, sys.argv[1:]))
