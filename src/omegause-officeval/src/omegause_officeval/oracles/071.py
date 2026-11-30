#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for OfficeVal task 071 (护鸟带.pptx).

Template ambiguities documented:
- Slide 1 WordArt ("白色外边蓝色填充"): exact blue hue and stroke width are unspecified;
  we apply #1E6CE0 solid text fill with a 1.5 pt #FFFFFF text outline (and subtle outer
  shadow) to the existing 60 pt Kaiti SC title in place, keeping its centered geometry.
- Slide 2 two-column card layout ("改成左右布局，护鸟带和驱鸟器各占一半...右上角空白处"):
  the original full-width #166534 rounded card (AutoShape 3) is narrowed to half width
  (15.52 cm x 13.41 cm) on the left and cloned symmetrically to the right with a #F6FAF7
  light card fill (0.71 cm center gap), scaling both rounded-rect photos to 5.00 cm squares
  in each card's top-right corner while preserving all original text paragraphs verbatim.
"""

from copy import deepcopy
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

from lxml import etree
from pptx import Presentation
from pptx.enum.text import PP_ALIGN

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
FILL_TAGS = ("noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill")
AFTER_LATIN = ("ea", "cs", "sym", "hlinkClick", "hlinkMouseOver", "rtl", "extLst")
AFTER_EA = ("cs", "sym", "hlinkClick", "hlinkMouseOver", "rtl", "extLst")


def _qa(tag):
    return f"{{{A_NS}}}{tag}"


def _qp(tag):
    return f"{{{P_NS}}}{tag}"


def _luminance(hex6):
    if not hex6 or len(hex6) != 6:
        return None
    vals = []
    for i in (0, 2, 4):
        c = int(hex6[i : i + 2], 16) / 255.0
        vals.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]


def _insert_before(parent, el, after_local_names):
    after_tags = {_qa(t) for t in after_local_names}
    for idx, child in enumerate(parent):
        if child.tag in after_tags:
            parent.insert(idx, el)
            return
    parent.append(el)


def _style_run(
    run,
    fill_hex=None,
    ln_hex=None,
    ln_pt=None,
    sz_pt=None,
    bold=None,
    font=None,
    shadow=False,
):
    r = run._r
    rPr = r.find(_qa("rPr"))
    if rPr is None:
        rPr = etree.Element(_qa("rPr"))
        r.insert(0, rPr)
    if sz_pt is not None:
        rPr.set("sz", str(int(round(sz_pt * 100))))
    if bold is not None:
        rPr.set("b", "1" if bold else "0")
    if ln_hex is not None:
        old_ln = rPr.find(_qa("ln"))
        if old_ln is not None:
            rPr.remove(old_ln)
        ln = etree.Element(_qa("ln"), w=str(int(round((ln_pt or 1.5) * 12700))))
        sf = etree.SubElement(ln, _qa("solidFill"))
        etree.SubElement(sf, _qa("srgbClr"), val=ln_hex)
        rPr.insert(0, ln)
    if fill_hex is not None:
        for t in FILL_TAGS:
            for old in rPr.findall(_qa(t)):
                rPr.remove(old)
        sf = etree.Element(_qa("solidFill"))
        etree.SubElement(sf, _qa("srgbClr"), val=fill_hex)
        idx = 1 if rPr.find(_qa("ln")) is not None else 0
        rPr.insert(idx, sf)
    if (
        shadow
        and rPr.find(_qa("effectLst")) is None
        and rPr.find(_qa("effectDag")) is None
    ):
        eff = etree.Element(_qa("effectLst"))
        shd = etree.SubElement(
            eff,
            _qa("outerShdw"),
            blurRad="38100",
            dist="25400",
            dir="5400000",
            algn="tl",
            rotWithShape="0",
        )
        clr = etree.SubElement(shd, _qa("srgbClr"), val="000000")
        etree.SubElement(clr, _qa("alpha"), val="30000")
        pos = sum(1 for k in ("ln",) + FILL_TAGS if rPr.find(_qa(k)) is not None)
        rPr.insert(pos, eff)
    if font is not None:
        latin = rPr.find(_qa("latin"))
        if latin is None:
            latin = etree.Element(_qa("latin"), typeface=font)
            _insert_before(rPr, latin, AFTER_LATIN)
        else:
            latin.set("typeface", font)
        ea = rPr.find(_qa("ea"))
        if ea is None:
            ea = etree.Element(_qa("ea"), typeface=font)
            _insert_before(rPr, ea, AFTER_EA)
        else:
            ea.set("typeface", font)


def _run_srgb(run):
    rPr = run._r.find(_qa("rPr"))
    if rPr is None:
        return None
    sf = rPr.find(_qa("solidFill"))
    srgb = sf.find(_qa("srgbClr")) if sf is not None else None
    return srgb.get("val").upper() if (srgb is not None and srgb.get("val")) else None


def _run_sz_pt(run):
    rPr = run._r.find(_qa("rPr"))
    sz = rPr.get("sz") if rPr is not None else None
    return int(sz) / 100.0 if (sz and sz.isdigit()) else None


def _config_box(shape, left, top, width, height, anchor="t", align_left=True):
    shape.left, shape.top, shape.width, shape.height = left, top, width, height
    body = shape.text_frame._txBody.find(_qa("bodyPr"))
    if body is not None:
        body.set("wrap", "square")
        body.set("anchor", anchor)
        body.set("lIns", "45720")
        body.set("rIns", "45720")
        body.set("tIns", "36000")
        body.set("bIns", "36000")
        for tag in ("spAutoFit", "normAutofit"):
            for el in body.findall(_qa(tag)):
                body.remove(el)
    if align_left:
        for p in shape.text_frame.paragraphs:
            if p.alignment is not None and not str(p.alignment).startswith("LEFT"):
                p.alignment = PP_ALIGN.LEFT


def _refresh_thumbnail_if_present(pptx_path):
    with zipfile.ZipFile(pptx_path, "r") as zf:
        thumbs = [n for n in zf.namelist() if n.startswith("docProps/thumbnail.")]
    if not thumbs or not (shutil.which("soffice") and shutil.which("pdftoppm")):
        return
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            [
                "soffice",
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                tmp,
                pptx_path,
            ],
            check=False,
        )
        pdf = os.path.join(
            tmp, os.path.splitext(os.path.basename(pptx_path))[0] + ".pdf"
        )
        out_base = os.path.join(tmp, "thumb")
        ext = os.path.splitext(thumbs[0])[1].lower()
        fmt = "-png" if ext == ".png" else "-jpeg"
        if os.path.exists(pdf):
            subprocess.run(
                [
                    "pdftoppm",
                    fmt,
                    "-f",
                    "1",
                    "-l",
                    "1",
                    "-singlefile",
                    "-scale-to-x",
                    "384",
                    "-scale-to-y",
                    "-1",
                    pdf,
                    out_base,
                ],
                check=False,
            )
        img_file = out_base + (".png" if ext == ".png" else ".jpg")
        if not os.path.exists(img_file):
            return
        with open(img_file, "rb") as fh:
            img_bytes = fh.read()
        rebuilt = os.path.join(tmp, "rebuilt.pptx")
        with (
            zipfile.ZipFile(pptx_path, "r") as zin,
            zipfile.ZipFile(rebuilt, "w", zipfile.ZIP_DEFLATED) as zout,
        ):
            for item in zin.infolist():
                zout.writestr(
                    item,
                    img_bytes
                    if item.filename == thumbs[0]
                    else zin.read(item.filename),
                )
        os.replace(rebuilt, pptx_path)


def solve(in_dir="/workspace/input", out_dir="/workspace/output"):
    if os.path.isdir(in_dir):
        cands = sorted(
            f
            for f in os.listdir(in_dir)
            if f.lower().endswith(".pptx") and not f.startswith("~$")
        )
        in_path = os.path.join(
            in_dir, "护鸟带.pptx" if "护鸟带.pptx" in cands else cands[0]
        )
    else:
        in_path = in_dir
    if out_dir.lower().endswith(".pptx"):
        os.makedirs(os.path.dirname(os.path.abspath(out_dir)), exist_ok=True)
        out_path = out_dir
    else:
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, os.path.basename(in_path))

    prs = Presentation(in_path)

    # Slide 1: WordArt on main title ("田间共生观察") — blue fill + white outline
    s1 = prs.slides[0]
    for sh in s1.shapes:
        if sh.has_text_frame and "田间共生观察" in sh.text_frame.text:
            body = sh.text_frame._txBody.find(_qa("bodyPr"))
            if body is not None:
                body.set("wrap", "square")
            for p in sh.text_frame.paragraphs:
                if "".join(r.text for r in p.runs).strip():
                    p.alignment = PP_ALIGN.CENTER
                for r in p.runs:
                    if r.text:
                        sz = _run_sz_pt(r) or 60.0
                        _style_run(
                            r,
                            fill_hex="1E6CE0",
                            ln_hex="FFFFFF",
                            ln_pt=1.5,
                            sz_pt=sz,
                            bold=False,
                            font="Kaiti SC",
                            shadow=True,
                        )

    # Slide 2: Symmetric left/right half-width cards with top-right photos
    s2 = prs.slides[1]
    pics, texts, panels = [], [], []
    for sh in s2.shapes:
        if sh.shape_type == 13:
            pics.append(sh)
        elif sh.has_text_frame and sh.text_frame.text.strip():
            texts.append(sh)
        else:
            panels.append(sh)

    panel_a = panels[0]
    panel_a.left, panel_a.top, panel_a.width, panel_a.height = (
        381000,
        635000,
        5588000,
        4826000,
    )
    panel_b_el = deepcopy(panel_a._element)
    max_id = max(int(v) for v in s2._element.xpath(".//@id") if str(v).isdigit())
    cnv = panel_b_el.find(".//" + _qp("cNvPr"))
    if cnv is not None:
        cnv.set("id", str(max_id + 1))
        cnv.set("name", f"AutoShape {max_id + 1}")
    sp_pr_b = panel_b_el.find(_qp("spPr"))
    xfrm_b = sp_pr_b.find(_qa("xfrm"))
    xfrm_b.find(_qa("off")).attrib.update({"x": "6223000", "y": "635000"})
    xfrm_b.find(_qa("ext")).attrib.update({"cx": "5588000", "cy": "4826000"})
    sf_b = sp_pr_b.find(_qa("solidFill"))
    if sf_b is not None:
        sf_b.clear()
        etree.SubElement(sf_b, _qa("srgbClr"), val="F6FAF7")
    panel_a._element.addnext(panel_b_el)

    pic_a, pic_b = sorted(pics, key=lambda s: (s.top, s.left))[:2]
    pic_a.left, pic_a.top, pic_a.width, pic_a.height = 3971000, 846000, 1800000, 1800000
    pic_b.left, pic_b.top, pic_b.width, pic_b.height = 9813000, 846000, 1800000, 1800000
    geom_a = pic_a._element.find(_qp("spPr")).find(_qa("prstGeom"))
    for pic in (pic_a, pic_b):
        sp_pr = pic._element.find(_qp("spPr"))
        geom = sp_pr.find(_qa("prstGeom"))
        if (geom is None or geom.get("prst") != "roundRect") and geom_a is not None:
            if geom is not None:
                sp_pr.remove(geom)
            sp_pr.insert(
                list(sp_pr).index(sp_pr.find(_qa("xfrm"))) + 1, deepcopy(geom_a)
            )
        ln = sp_pr.find(_qa("ln"))
        if ln is not None and ln.find(_qa("noFill")) is None:
            ln.clear()
            etree.SubElement(ln, _qa("noFill"))

    a_title = next(s for s in texts if "护鸟带「" in s.text_frame.text)
    b_title = next(s for s in texts if "驱鸟器「" in s.text_frame.text)
    a_body1 = next(s for s in texts if "材质：" in s.text_frame.text)
    a_body2 = next(s for s in texts if "该装置适合" in s.text_frame.text)
    b_body = next(s for s in texts if "内置分时播放模块" in s.text_frame.text)

    _config_box(a_title, 597000, 846000, 3276000, 432000, anchor="ctr")
    _config_box(b_title, 6439000, 846000, 3276000, 432000, anchor="ctr")
    _config_box(a_body1, 597000, 1350000, 3276000, 1728000, anchor="t")
    _config_box(a_body2, 597000, 3150000, 5112000, 2088000, anchor="t")
    _config_box(b_body, 6439000, 1350000, 3276000, 1728000, anchor="t")

    for sh, color in ((a_title, "FFFFFF"), (b_title, "135E35")):
        for p in sh.text_frame.paragraphs:
            for r in p.runs:
                if r.text:
                    _style_run(
                        r, fill_hex=color, sz_pt=24.0, bold=True, font="Noto Sans SC"
                    )

    ref_sz = next(
        (
            _run_sz_pt(r)
            for p in a_body1.text_frame.paragraphs
            for r in p.runs
            if r.text and _run_sz_pt(r)
        ),
        13.5,
    )
    body_sz = ref_sz if 13.0 <= ref_sz <= 14.0 else 13.5
    for sh in (a_body1, a_body2):
        for p in sh.text_frame.paragraphs:
            for r in p.runs:
                if r.text:
                    cur = _run_srgb(r)
                    fill = cur if (cur and (_luminance(cur) or 0) >= 0.55) else "FFFFFF"
                    sz = _run_sz_pt(r)
                    _style_run(
                        r,
                        fill_hex=fill,
                        sz_pt=sz if (sz and 13.0 <= sz <= 14.0) else body_sz,
                        font="Noto Sans SC",
                    )

    for p in b_body.text_frame.paragraphs:
        for r in p.runs:
            if r.text:
                cur = _run_srgb(r)
                fill = cur if (cur and (_luminance(cur) or 1) <= 0.25) else "1F2937"
                sz = _run_sz_pt(r)
                _style_run(
                    r,
                    fill_hex=fill,
                    sz_pt=sz if (sz and 13.0 <= sz <= 14.0) else body_sz,
                    font="Noto Sans SC",
                )

    prs.save(out_path)
    _refresh_thumbnail_if_present(out_path)


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
