"""Apply the requested font and size to both flow diagrams and narrow their labels."""

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from pptx import Presentation

_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
FONT_NAME = "宋体"
TARGET_SZ = 600  # 6 pt in hundredths of a point
EMU_PER_CM = 360000

ITEM_SHAPES = {
    (1, "矩形 51"),
    (1, "文本框 81"),
    (1, "文本框 84"),
    (1, "圆角矩形 37"),
}


def _q(tag: str) -> str:
    return f"{{{_A}}}{tag}"


_AFTER_LATIN = {
    _q("ea"), _q("cs"), _q("sym"),
    _q("hlinkClick"), _q("hlinkMouseOver"), _q("rtl"), _q("extLst"),
}
_AFTER_EA = _AFTER_LATIN - {_q("ea")}


def _iter_shapes(shapes):
    for sh in shapes:
        yield sh
        if hasattr(sh, "shapes"):
            yield from _iter_shapes(sh.shapes)


def _set_font_node(rpr, tag: str, typeface: str, after_tags: set) -> None:
    node = rpr.find(_q(tag))
    if node is None:
        node = rpr.makeelement(_q(tag))
        for idx, child in enumerate(rpr):
            if child.tag in after_tags:
                rpr.insert(idx, node)
                break
        else:
            rpr.append(node)
    node.attrib.clear()
    node.set("typeface", typeface)


def _apply_rpr(rpr, unbold: bool) -> None:
    rpr.set("sz", str(TARGET_SZ))
    _set_font_node(rpr, "latin", FONT_NAME, _AFTER_LATIN)
    _set_font_node(rpr, "ea", FONT_NAME, _AFTER_EA)
    cs = rpr.find(_q("cs"))
    if cs is not None:
        cs.attrib.clear()
        cs.set("typeface", FONT_NAME)
    if unbold and "b" in rpr.attrib:
        del rpr.attrib["b"]


def _format_shape_text(sh, unbold: bool) -> None:
    if not sh.has_text_frame or not sh.text_frame.text.strip():
        return
    tx_body = sh._element.find(f"{{{_P}}}txBody")
    if tx_body is None:
        tx_body = sh._element.find(_q("txBody"))
    if tx_body is None:
        return
    body_pr = tx_body.find(_q("bodyPr"))
    if body_pr is not None:
        norm_fit = body_pr.find(_q("normAutofit"))
        if norm_fit is not None:
            norm_fit.attrib.pop("fontScale", None)
            norm_fit.attrib.pop("lnSpcReduction", None)
    for tag in ("r", "br"):
        for run_el in tx_body.findall(f".//{_q(tag)}"):
            rpr = run_el.find(_q("rPr"))
            if rpr is None:
                rpr = run_el.makeelement(_q("rPr"))
                run_el.insert(0, rpr)
            _apply_rpr(rpr, unbold)
    for tag in ("defRPr", "endParaRPr"):
        for rpr in tx_body.findall(f".//{_q(tag)}"):
            _apply_rpr(rpr, unbold)


def _refresh_thumbnail(pptx_path: str) -> None:
    with zipfile.ZipFile(pptx_path, "r") as zin:
        if "docProps/thumbnail.jpeg" not in zin.namelist():
            return
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    pdftoppm = shutil.which("pdftoppm")
    if not (soffice and pdftoppm):
        return
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp) / "lo_profile"
        subprocess.run(
            [soffice, f"-env:UserInstallation=file://{profile}",
             "--headless", "--convert-to", "pdf", "--outdir", tmp, pptx_path],
            check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
        )
        pdfs = list(Path(tmp).glob("*.pdf"))
        if not pdfs:
            return
        thumb_base = str(Path(tmp) / "thumb")
        subprocess.run(
            [pdftoppm, "-jpeg", "-r", "96", "-f", "1", "-l", "1", "-singlefile",
             str(pdfs[0]), thumb_base],
            check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
        )
        jpg = Path(thumb_base + ".jpg")
        if not jpg.is_file() or jpg.stat().st_size == 0:
            return
        thumb_bytes = jpg.read_bytes()
        tmp_pptx = Path(tmp) / "updated.pptx"
        with zipfile.ZipFile(pptx_path, "r") as zin, \
                zipfile.ZipFile(tmp_pptx, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = thumb_bytes if item.filename == "docProps/thumbnail.jpeg" else zin.read(item.filename)
                zout.writestr(item, data)
        shutil.move(str(tmp_pptx), pptx_path)


def solve(in_dir: str = "/workspace/input", out_dir: str = "/workspace/output") -> None:
    os.makedirs(out_dir, exist_ok=True)
    preferred = os.path.join(in_dir, "流程图.pptx")
    if os.path.isfile(preferred):
        in_path = preferred
    else:
        cands = sorted(
            f for f in os.listdir(in_dir)
            if f.lower().endswith(".pptx") and not f.startswith("~$")
        )
        if not cands:
            raise FileNotFoundError(f"No .pptx file found in {in_dir}")
        in_path = os.path.join(in_dir, cands[0])

    prs = Presentation(in_path)
    smap = {}
    for si, slide in enumerate(prs.slides, 1):
        for sh in slide.shapes:
            smap.setdefault((si, sh.name), sh)
        for sh in _iter_shapes(slide.shapes):
            _format_shape_text(sh, unbold=((si, sh.name) in ITEM_SHAPES))

    s1_targets = [
        ("圆角矩形 37", "矩形 52", 7.6),
        ("矩形 51", "等腰三角形 47", 7.2),
        ("文本框 81", "等腰三角形 48", 5.5),
        ("文本框 84", "等腰三角形 49", 5.5),
    ]
    for name, ref_name, width_cm in s1_targets:
        sh, ref = smap.get((1, name)), smap.get((1, ref_name))
        if sh is not None and ref is not None:
            sh.width = int(round(width_cm * EMU_PER_CM))
            sh.left = int(ref.left) + (int(ref.width) - int(sh.width)) // 2

    s2_top = smap.get((2, "圆角矩形 21"))
    s2_left = smap.get((2, "矩形 11"))
    s2_right = smap.get((2, "矩形 23"))
    if s2_top is not None and s2_left is not None and s2_right is not None:
        row_center = (int(s2_left.left) + int(s2_right.left) + int(s2_right.width)) // 2
        s2_top.width = int(round(7.2 * EMU_PER_CM))
        s2_top.left = row_center - int(s2_top.width) // 2

    out_path = os.path.join(out_dir, os.path.basename(in_path))
    prs.save(out_path)
    _refresh_thumbnail(out_path)


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
