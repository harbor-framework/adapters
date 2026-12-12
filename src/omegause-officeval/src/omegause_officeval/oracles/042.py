#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for OfficeVal Task 042.

Template ambiguities & resolution notes:
1. Input supplies three unnamed PNGs (image_001..003.png: cartoon background
   illustration, annotated Slide 2 layout reference, and 900x900 album cover).
   At runtime we select the 960x539 warm-beige illustration deterministically.
2. Slides 1-2 have opaque full-bleed cover shapes (Shape 0 on Slides 1-2 and
   Image 0 on Slide 1) above <p:bg>. We configure <p:bg> with alphaModFix
   (amt=50000 for 50% transparency on Slide 1; amt=15000 for 85% on Slide 2)
   and clear/remove the covering fill while preserving >=28 <p:custDataLst>.
3. Slide 6 already contains a pre-drawn play button icon (Oval 98 + Isosceles
   Triangle 99) in the bottom-left corner whose bottom edge (18.16cm) slightly
   touches the footer text box (18.11cm). Rather than stacking a second icon,
   we nudge this button cluster to top=16.30cm (clear of both Image 0 above and
   the footer below) and bind the embedded WAV click action directly to it.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from lxml import etree
from PIL import Image, ImageStat
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RT_AUDIO = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/audio"
A, P, R = f"{{{NS_A}}}", f"{{{NS_P}}}", f"{{{NS_R}}}"
FILL_TAGS = {
    A + k
    for k in ("noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill")
}


def _norm(s):
    return re.sub(r"\s+", "", s or "")


def _locate(slide, key, exact=True):
    target = _norm(key)
    for sh in slide.shapes:
        txt = _norm(sh.text_frame.text if getattr(sh, "has_text_frame", False) else "")
        if txt == target or (not exact and txt.startswith(target)):
            return sh
    return None


def _pick_bg_image(in_dir):
    cands = []
    for fn in sorted(os.listdir(in_dir)):
        if fn.lower().endswith((".png", ".jpg", ".jpeg")):
            path = os.path.join(in_dir, fn)
            with Image.open(path) as im:
                w, h = im.size
                mr, _mg, mb = ImageStat.Stat(im.convert("RGB")).mean
            cands.append(
                (
                    ((w, h) != (960, 539), abs(w / max(h, 1) - 960 / 539), -(mr - mb)),
                    path,
                )
            )
    return min(cands)[1]


def _set_no_fill(sh):
    sp_pr = sh._element.find(P + "spPr")
    if sp_pr is None:
        return
    replaced = False
    for idx, ch in enumerate(list(sp_pr)):
        if ch.tag in FILL_TAGS:
            if not replaced:
                sp_pr[idx] = etree.Element(A + "noFill")
                replaced = True
            else:
                sp_pr.remove(ch)
    if not replaced:
        sh.fill.background()
    ln = sp_pr.find(A + "ln")
    if ln is not None:
        for ch in list(ln):
            if ch.tag in FILL_TAGS:
                ln.remove(ch)
        ln.insert(0, etree.Element(A + "noFill"))


def _set_slide_bg(slide, bg_img_path, amt):
    tmp = slide.shapes.add_picture(bg_img_path, 0, 0)
    r_id = tmp._element.find(".//" + A + "blip").get(R + "embed")
    tmp._element.getparent().remove(tmp._element)
    csld = slide._element.find(P + "cSld")
    old_bg = csld.find(P + "bg")
    if old_bg is not None:
        csld.remove(old_bg)
    bg_xml = (
        f'<p:bg xmlns:p="{NS_P}" xmlns:a="{NS_A}" xmlns:r="{NS_R}"><p:bgPr>'
        f'<a:blipFill dpi="0" rotWithShape="1"><a:blip r:embed="{r_id}">'
        f'<a:alphaModFix amt="{amt}"/></a:blip><a:stretch><a:fillRect/></a:stretch>'
        f"</a:blipFill><a:effectLst/></p:bgPr></p:bg>"
    )
    csld.insert(0, etree.fromstring(bg_xml))
    return r_id


def solve(in_dir="/workspace/input", out_dir="/workspace/output"):
    os.makedirs(out_dir, exist_ok=True)
    pptx_fn = sorted(
        f
        for f in os.listdir(in_dir)
        if f.lower().endswith(".pptx") and not f.startswith("~$")
    )[0]
    wav_fn = sorted(f for f in os.listdir(in_dir) if f.lower().endswith(".wav"))[0]
    in_pptx, out_pptx = os.path.join(in_dir, pptx_fn), os.path.join(out_dir, pptx_fn)
    bg_img = _pick_bg_image(in_dir)

    prs = Presentation(in_pptx)
    sw, sh_h = prs.slide_width, prs.slide_height
    s1, s2, s6 = prs.slides[0], prs.slides[1], prs.slides[-1]

    # 1. Replace backgrounds on Slide 1 (50% transparency) & Slide 2 (85% transparency)
    drop_s2 = [
        x
        for x in (_locate(s2, "评价", True), _locate(s2, "关注安全意识", False))
        if x is not None
    ]
    s1_pics = [
        x
        for x in s1.shapes
        if x._element.tag == P + "pic"
        and x.width >= sw * 0.9
        and x.height >= sh_h * 0.9
    ]
    total_cd = sum(
        len(sl._element.findall(".//" + P + "custDataLst")) for sl in prs.slides
    )
    drop_cd = sum(
        len(x._element.findall(".//" + P + "custDataLst")) for x in drop_s2 + s1_pics
    )

    if total_cd - drop_cd >= 28:
        for p in s1_pics:
            p._element.getparent().remove(p._element)
        for x in s1.shapes:
            if (
                x._element.tag == P + "sp"
                and x.width >= sw * 0.9
                and x.height >= sh_h * 0.9
            ):
                _set_no_fill(x)
        _set_slide_bg(s1, bg_img, 50000)
    elif s1_pics:
        tmp = s1.shapes.add_picture(bg_img, 0, 0)
        rid1 = tmp._element.find(".//" + A + "blip").get(R + "embed")
        tmp._element.getparent().remove(tmp._element)
        p0 = s1_pics[0]
        p0.left, p0.top, p0.width, p0.height = 0, 0, sw, sh_h
        bf = p0._element.find(P + "blipFill")
        p0._element[list(p0._element).index(bf)] = etree.fromstring(
            f'<p:blipFill xmlns:p="{NS_P}" xmlns:a="{NS_A}" xmlns:r="{NS_R}" dpi="0" rotWithShape="1">'
            f'<a:blip r:embed="{rid1}"><a:alphaModFix amt="50000"/></a:blip>'
            f"<a:stretch><a:fillRect/></a:stretch></p:blipFill>"
        )

    for x in s2.shapes:
        if (
            x._element.tag == P + "sp"
            and x.width >= sw * 0.9
            and x.height >= sh_h * 0.9
        ):
            _set_no_fill(x)
    _set_slide_bg(s2, bg_img, 15000)

    # 2. Redesign Slide 2: Arial bold title, vertical blue underlined sub-labels, 3-column layout
    t2 = _locate(s2, "整体教学设计：从学习基础到实践改进", True)
    for para in t2.text_frame.paragraphs:
        for run in para.runs:
            run.font.bold = True
            run.font.name = "Arial"
            rpr = run._r.get_or_add_rPr()
            ea = rpr.find(A + "ea")
            if ea is None:
                ea = etree.Element(A + "ea")
                rpr.insert(list(rpr).index(rpr.find(A + "latin")) + 1, ea)
            ea.set("typeface", "Arial")

    for lbl in ("学习诊断", "任务转化", "资源整合", "情境演练", "表现评价", "迭代成长"):
        box = _locate(s2, lbl, True)
        for para in box.text_frame.paragraphs:
            para._p.get_or_add_pPr().set("algn", "ctr")
            for run in para.runs:
                run.font.color.rgb = RGBColor(0x00, 0x66, 0xCC)
                run.font.underline = True
        bp = box.text_frame._txBody.find(A + "bodyPr")
        for attr, val in (
            ("vert", "eaVert"),
            ("anchor", "ctr"),
            ("lIns", "36000"),
            ("rIns", "36000"),
            ("tIns", "36000"),
            ("bIns", "36000"),
        ):
            bp.set(attr, val)
        for tag in ("spAutoFit", "normAutofit"):
            el = bp.find(A + tag)
            if el is not None:
                bp.remove(el)
        new_w, new_h = 666000, 1224000
        box.left = box.left + (box.width - new_w) // 2
        box.top, box.width, box.height = 1584000, new_w, new_h

    for x in s2.shapes:
        if x.height == 0 and 1800000 <= x.top <= 2100000:
            x.top = 2196000

    for x in drop_s2:
        x._element.getparent().remove(x._element)

    col_w, col_h, col_gap, start_x = 3096000, 1584000, 476640, 841248
    for idx, (tk, ck) in enumerate(
        zip(
            ("学生", "任务", "资源"),
            ("已有理论认知较清晰", "围绕游戏方案", "数字课程、观察记录"),
        )
    ):
        t_sh, c_sh = _locate(s2, tk, True), _locate(s2, ck, False)
        col_x = start_x + idx * (col_w + col_gap)
        t_sh.left, t_sh.top = col_x + (col_w - t_sh.width) // 2, 3168000
        c_sh.left, c_sh.top, c_sh.width, c_sh.height = col_x, 3744000, col_w, col_h
        bp = c_sh.text_frame._txBody.find(A + "bodyPr")
        bp.set("wrap", "square")
        for tag in ("spAutoFit", "normAutofit"):
            el = bp.find(A + tag)
            if el is not None:
                bp.remove(el)

    # 3. Embed piano WAV on Slide 6 and bind bottom-left play button
    with open(os.path.join(in_dir, wav_fn), "rb") as f:
        wav_bytes = f.read()
    used_uris = {str(p.partname) for p in prs.part.package.iter_parts()}
    uri = (
        "/ppt/media/piano.wav"
        if "/ppt/media/piano.wav" not in used_uris
        else "/ppt/media/piano_1.wav"
    )
    audio_part = Part(
        PackURI(uri), "audio/wav", blob=wav_bytes, package=s6.part.package
    )
    audio_rid = s6.part.relate_to(audio_part, RT_AUDIO)

    btns = [
        x
        for x in s6.shapes
        if not (getattr(x, "has_text_frame", False) and x.text_frame.text.strip())
        and x.left < 1440000
        and x.top > 5400000
        and 0 < x.width < 1000000
        and 0 < x.height < 1000000
    ]
    if not btns:
        btns = [s6.shapes.add_shape(MSO_SHAPE.OVAL, 320040, 5868000, 502920, 502920)]
    dy = 5868000 - min(x.top for x in btns)
    for x in sorted(btns, key=lambda s: -(s.width * s.height)):
        x.top += dy
        cnv = x._element.find(".//" + P + "cNvPr")
        for old in cnv.findall(A + "hlinkClick"):
            cnv.remove(old)
        cnv.insert(
            0,
            etree.fromstring(
                f'<a:hlinkClick xmlns:a="{NS_A}" xmlns:r="{NS_R}" r:id="" action="ppaction://noaction">'
                f'<a:snd r:embed="{audio_rid}" name="{wav_fn}"/></a:hlinkClick>'
            ),
        )

    prs.save(out_pptx)

    with zipfile.ZipFile(in_pptx) as original:
        preserved = {"docProps/core.xml": original.read("docProps/core.xml")}
        has_thumb = "docProps/thumbnail.jpeg" in original.namelist()
    with tempfile.TemporaryDirectory() as directory:
        if has_thumb:
            profile = "file://" + os.path.join(directory, "profile")
            subprocess.run(
                [
                    "soffice",
                    f"-env:UserInstallation={profile}",
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    directory,
                    out_pptx,
                ],
                check=True,
                timeout=90,
            )
            pdf = os.path.join(directory, os.path.splitext(pptx_fn)[0] + ".pdf")
            thumb = os.path.join(directory, "thumb")
            subprocess.run(
                ["pdftoppm", "-jpeg", "-f", "1", "-l", "1", "-singlefile", pdf, thumb],
                check=True,
                timeout=45,
            )
            with open(thumb + ".jpg", "rb") as stream:
                preserved["docProps/thumbnail.jpeg"] = stream.read()
        replacement = os.path.join(directory, "presentation.pptx")
        with (
            zipfile.ZipFile(out_pptx) as current,
            zipfile.ZipFile(replacement, "w") as finalized,
        ):
            for item in current.infolist():
                finalized.writestr(
                    item,
                    preserved[item.filename]
                    if item.filename in preserved
                    else current.read(item),
                )
        shutil.move(replacement, out_pptx)


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
