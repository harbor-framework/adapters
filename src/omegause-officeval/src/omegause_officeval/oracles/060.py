"""Resize the fourth slide's background and render its updated preview."""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from lxml import etree
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE


def solve(inputs: Path, output: Path):
    (source,) = inputs.glob("*.pptx")
    deck = Presentation(source)
    slide = deck.slides[3]
    (photo,) = [s for s in slide.shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE]
    photo.left = photo.top = 0
    photo.width, photo.height = deck.slide_width, deck.slide_height
    slide_xml = etree.tostring(
        slide._element, encoding="UTF-8", xml_declaration=True, standalone=True
    )
    part = str(slide.part.partname).lstrip("/")
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp:
        work = Path(temp)
        draft = work / "slides.pptx"
        with ZipFile(source) as original, ZipFile(draft, "w") as edited:
            for member in original.infolist():
                edited.writestr(
                    member,
                    slide_xml if member.filename == part else original.read(member),
                )
        subprocess.run(
            [
                "soffice",
                "-env:UserInstallation=" + (work / "profile").as_uri(),
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                temp,
                str(draft),
            ],
            check=True,
        )
        subprocess.run(
            [
                "pdftoppm",
                "-f",
                "4",
                "-l",
                "4",
                "-scale-to",
                "384",
                "-singlefile",
                "-jpeg",
                str(work / "slides.pdf"),
                str(work / "preview"),
            ],
            check=True,
        )
        preview = (work / "preview.jpg").read_bytes()
        with ZipFile(draft) as edited, ZipFile(output / source.name, "w") as final:
            for member in edited.infolist():
                final.writestr(
                    member,
                    preview
                    if member.filename == "docProps/thumbnail.jpeg"
                    else edited.read(member),
                )


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
