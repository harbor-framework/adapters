#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for the public OfficeVal PPTX editing task.

Template ambiguities & resolution notes:
1. Slide 1 ("比之前大2-3磅"): increase cover text sizes by +2.5 pt (midpoint of 2-3 pt)
   and slightly widen/heighten text frames without overlapping the right illustration,
   while keeping the bottom-right page number "01" at 8 pt.
2. Slide 2 ("换成和第三页一样的米黄色背景"): set slide background to #FFF7E8 to match
   Slide 3, lighten any dark-mode shape fills, and switch text/bullet colors to dark
   charcoal/slate while preserving theme font references (+mj-lt / +mn-lt).
3. Slide 3 ("右侧添加一张图片，图宽12厘米"): place the blackboard illustration at x=21.0 cm
   (width=12.0 cm, locked aspect ratio) without narrowing the 25.15 cm single-line objectives.
4. Slide 4 ("图片放左侧，文字内容放右侧"): move image to x=1.905 cm and shift title,
   subtitle, header divider, and body text to the right column aligned at x=18.0 cm.
5. Slide 5 ("加上两幅图，添加在PPT空白处"): place both comic strip images in the largest
   zero-overlap blank band while keeping the 22 pt bottom prompt at y=14.35 cm.
6. Slide 6 ("箭头后的内容都删掉，改成两行横线"): retain the four "→" arrows and add two
   vertically separated 6.5 cm straight line connectors per row (8 lines total).
7. Animations & transitions: use 8 distinct click-triggered entrance presets in
   subtitle->content order on Slides 8 & 9 (excluding Slide 9 dividers), 1 uniform
   click-triggered entrance preset across Slide 11's 6 speech bubbles (excluding title),
   and 18 distinct ECMA-376 slide transitions across all 18 slides.
"""

import io
import os
import posixpath
import re
import sys
import zipfile
from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR
from pptx.util import Cm, Pt

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
V_NS = "urn:schemas-microsoft-com:vml"
EMU_CM = 360000.0
SLD_ORDER = ["cSld", "clrMapOvr", "transition", "timing", "extLst"]
ENTR_8 = [(10, 0, "fade"), (22, 4, "wipe(down)"), (16, 16, "split(inVertical)"), (3, 10, "blinds(horizontal)"),
          (4, 16, "box(in)"), (5, 10, "checkerboard(across)"), (6, 16, "circle(in)"), (9, 0, "dissolve")]
TRANS_18 = ["fade", "push", "wipe", "split", "cut", "randomBar", "circle", "diamond", "plus",
            "wedge", "wheel", "blinds", "checker", "comb", "cover", "dissolve", "pull", "zoom"]


def norm(s):
    return re.sub(r"\s+", " ", (s or "").replace("\xa0", " ")).strip()


def box_cm(sh):
    if None in (sh.left, sh.top, sh.width, sh.height):
        return None
    l, t = sh.left / EMU_CM, sh.top / EMU_CM
    return (l, t, l + sh.width / EMU_CM, t + sh.height / EMU_CM)


def overlaps(b1, b2):
    return min(b1[2], b2[2]) > max(b1[0], b2[0]) and min(b1[3], b2[3]) > max(b1[1], b2[1])


def insert_sld_child(sld_el, new_el, tag_name):
    idx = SLD_ORDER.index(tag_name)
    for i, ch in enumerate(sld_el):
        ln = ch.tag.split("}")[-1]
        if ln in SLD_ORDER and SLD_ORDER.index(ln) > idx:
            sld_el.insert(i, new_el)
            return
    sld_el.append(new_el)


def set_cream_bg(slide):
    cSld = slide._element.find(f"{{{P_NS}}}cSld")
    old = cSld.find(f"{{{P_NS}}}bg")
    if old is not None:
        cSld.remove(old)
    bg = etree.fromstring(
        f'<p:bg xmlns:p="{P_NS}" xmlns:a="{A_NS}"><p:bgPr>'
        f'<a:solidFill><a:srgbClr val="FFF7E8"/></a:solidFill><a:effectLst/>'
        f'</p:bgPr></p:bg>'
    )
    cSld.insert(0, bg)


def set_single_text(sh, text):
    tx = sh.text_frame._txBody
    ps = tx.findall(f"{{{A_NS}}}p")
    for p in ps[1:]:
        tx.remove(p)
    para = sh.text_frame.paragraphs[0]
    if para.runs:
        para.runs[0].text = text
        for r in para.runs[1:]:
            r._r.getparent().remove(r._r)
    else:
        para.text = text


def extract_docx_images(docx_path):
    with zipfile.ZipFile(docx_path) as zf:
        rels = etree.fromstring(zf.read("word/_rels/document.xml.rels"))
        rmap = {}
        for rel in rels:
            tgt = rel.get("Target", "")
            rmap[rel.get("Id")] = tgt.lstrip("/") if tgt.startswith("/") else posixpath.normpath(posixpath.join("word", tgt))
        doc = etree.fromstring(zf.read("word/document.xml"))
        paras = doc.findall(f".//{{{W_NS}}}p")
        ptxts = ["".join(p.itertext()).strip() for p in paras]
        imgs = []
        near_rs = getattr(Image, "Resampling", Image).NEAREST
        for pi, p in enumerate(paras):
            rids = [b.get(f"{{{R_NS}}}embed") for d in p.findall(f".//{{{W_NS}}}drawing")
                    for b in d.findall(f".//{{{A_NS}}}blip")[:1] if b.get(f"{{{R_NS}}}embed")]
            rids += [im.get(f"{{{R_NS}}}id") for pc in p.findall(f".//{{{W_NS}}}pict")
                     for im in pc.findall(f".//{{{V_NS}}}imagedata")[:1] if im.get(f"{{{R_NS}}}id")]
            for rid in rids:
                part = rmap.get(rid, "")
                if part not in zf.namelist():
                    continue
                raw = zf.read(part)
                im = Image.open(io.BytesIO(raw))
                w, h = im.size
                if im.format not in ("BMP", "GIF", "JPEG", "PNG", "TIFF", "WMF"):
                    buf = io.BytesIO()
                    im.save(buf, format="PNG")
                    raw = buf.getvalue()
                rgb = im.convert("RGB").resize((24, 24), near_rs)
                cream = sum(1 for r, g, b in rgb.getdata() if abs(r - 255) <= 12 and abs(g - 247) <= 12 and abs(b - 232) <= 12)
                is_ss = (1.65 <= w / max(1, h) <= 1.90) and (cream / 576.0 > 0.55)
                imgs.append({"p": pi, "blob": raw, "w": w, "h": h, "is_ss": is_ss, "id": len(imgs)})

    def p_idx(*keys):
        return next((i for i, t in enumerate(ptxts) if any(k in t for k in keys)), len(ptxts))

    used = set()

    def pick(lo, hi, k):
        c = [x for x in imgs if lo <= x["p"] < hi]
        if len(c) > k:
            ns = [x for x in c if not x["is_ss"]]
            c = ns[-k:] if len(ns) >= k else c[-k:]
        if len(c) < k:
            c += [x for x in imgs if x["id"] not in used and not x["is_ss"] and x not in c][:k - len(c)]
        used.update(x["id"] for x in c[:k])
        return c[:k]

    i3, i4, i5, i6 = p_idx("第三页"), p_idx("第四页"), p_idx("第五页"), p_idx("第六页")
    i10, i11 = p_idx("第十页", "Match five stages"), p_idx("第十一页")
    return pick(i3, i4, 1), pick(i5, i6, 2), pick(i10, i11, 1)


def set_click_entr_animations(slide, spid_effects):
    for old in list(slide._element.findall(f"{{{P_NS}}}timing")):
        slide._element.remove(old)
    nid = [2]

    def nxt():
        nid[0] += 1
        return nid[0]

    groups_xml = []
    for spid, (pid, psub, flt) in spid_effects:
        groups_xml.append(
            f'<p:par><p:cTn id="{nxt()}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst>'
            f'<p:childTnLst><p:par><p:cTn id="{nxt()}" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst>'
            f'<p:childTnLst><p:par><p:cTn id="{nxt()}" presetID="{pid}" presetClass="entr" presetSubtype="{psub}" '
            f'fill="hold" nodeType="clickEffect"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>'
            f'<p:set><p:cBhvr><p:cTn id="{nxt()}" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst>'
            f'</p:cTn><p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl><p:attrNameLst><p:attrName>style.visibility</p:attrName>'
            f'</p:attrNameLst></p:cBhvr><p:to><p:strVal val="visible"/></p:to></p:set>'
            f'<p:animEffect transition="in" filter="{flt}"><p:cBhvr><p:cTn id="{nxt()}" dur="500"/>'
            f'<p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl></p:cBhvr></p:animEffect>'
            f'</p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par></p:childTnLst></p:cTn></p:par>'
        )
    timing = etree.fromstring(
        f'<p:timing xmlns:p="{P_NS}"><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot">'
        f'<p:childTnLst><p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq">'
        f'<p:childTnLst>{"".join(groups_xml)}</p:childTnLst></p:cTn>'
        f'<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
        f'<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
        f'</p:seq></p:childTnLst></p:cTn></p:par></p:tnLst></p:timing>'
    )
    insert_sld_child(slide._element, timing, "timing")


def pair_sub_content(slide, subs):
    tx = [(sh, norm(sh.text_frame.text)) for sh in slide.shapes if sh.has_text_frame and norm(sh.text_frame.text)]
    excl = {sh.shape_id for sh, t in tx if box_cm(sh) and (box_cm(sh)[1] < 3.5 or (box_cm(sh)[0] >= 27.5 and box_cm(sh)[1] >= 15.5 and t.isdigit()))}
    found = [next(sh for sh, t in tx if t.lower() == n.lower() and sh.shape_id not in excl) for n in subs]
    fids = {sh.shape_id for sh in found}
    seq = []
    for sub in found:
        sb = box_cm(sub)
        cands = []
        for sh, t in tx:
            b = box_cm(sh)
            if sh.shape_id in excl | fids or len(t) < 3 or not b:
                continue
            if abs(b[1] - sb[1]) <= 0.5 and b[0] > sb[0] + 0.1:
                cands.append((0, b[0], sh))
            elif b[1] > sb[1] + 0.1 and abs(b[0] - sb[0]) <= 2.5:
                cands.append((1, b[1], sh))
        cands.sort(key=lambda x: (x[0], x[1]))
        seq.extend([sub.shape_id, cands[0][2].shape_id])
    return seq


def eff_pt(run, para, sh, fallback):
    if run.font.size is not None:
        return run.font.size.pt
    for holder in (para._p.find(f"{{{A_NS}}}pPr"), sh.text_frame._txBody.find(f"{{{A_NS}}}lstStyle")):
        if holder is not None:
            for d in holder.iter(f"{{{A_NS}}}defRPr"):
                if (d.get("sz") or "").isdigit():
                    return int(d.get("sz")) / 100.0
    return fallback


def solve(in_dir="/workspace/input", out_path="/workspace/output"):
    docx_name = next(f for f in sorted(os.listdir(in_dir)) if f.lower().endswith(".docx") and not f.startswith("~$"))
    pptx_name = next(f for f in sorted(os.listdir(in_dir)) if f.lower().endswith(".pptx") and not f.startswith("~$"))
    img3, img5, img10 = extract_docx_images(os.path.join(in_dir, docx_name))
    prs = Presentation(os.path.join(in_dir, pptx_name))
    slides = list(prs.slides)

    # Slide 1: +2.5 pt on cover text (skip page number "01"), keep boxes clear of right image
    s1 = slides[0]
    pic1_x = min((s.left for s in s1.shapes if s._element.tag.endswith("}pic")), default=Cm(18.0))
    s1_txts = sorted([s for s in s1.shapes if s.has_text_frame and norm(s.text_frame.text) not in ("", "01")], key=lambda s: s.top)
    for idx, sh in enumerate(s1_txts):
        tlow = norm(sh.text_frame.text).lower()
        fb = 13.0 if "unit 3" in tlow else 26.0 if "comics" in tlow else 42.0 if "lab" in tlow else 16.0 if "build" in tlow else 17.0
        for para in sh.text_frame.paragraphs:
            for run in para.runs:
                if (run.text or "").strip():
                    run.font.size = Pt(eff_pt(run, para, sh, fb) + 2.5)
            for d in para._p.iter(f"{{{A_NS}}}defRPr"):
                if (d.get("sz") or "").isdigit():
                    d.set("sz", str(int(d.get("sz")) + 250))
        sh.width = max(sh.width, Cm(4.5)) if "unit 3" in tlow else min(max(int(sh.width * 1.18), Cm(15.5)), pic1_x - sh.left - Cm(0.25))
        nxt_top = s1_txts[idx + 1].top if idx + 1 < len(s1_txts) else prs.slide_height - Cm(0.3)
        sh.height = min(int(sh.height * 1.22), max(sh.height, nxt_top - sh.top - Cm(0.08)))

    # Slide 2: cream #FFF7E8 background + dark readable text & softened dark-card fills
    s2, s3 = slides[1], slides[2]
    set_cream_bg(s2)
    div3 = next((s for s in s3.shapes if not s.has_text_frame or not norm(s.text_frame.text)), None)
    for sh in s2.shapes:
        if sh._element.tag.endswith("}pic"):
            continue
        if sh.height == 0 and div3 is not None:
            ln2, ln3 = sh._element.find(f".//{{{A_NS}}}ln"), div3._element.find(f".//{{{A_NS}}}ln")
            if ln2 is not None and ln3 is not None:
                ln2.getparent().replace(ln2, etree.fromstring(etree.tostring(ln3)))
            continue
        spPr = sh._element.find(f"{{{P_NS}}}spPr")
        if spPr is not None:
            for srgb in spPr.findall(f"./{{{A_NS}}}solidFill/{{{A_NS}}}srgbClr"):
                hx = srgb.get("val", "FFFFFF")
                if 0.299 * int(hx[:2], 16) + 0.587 * int(hx[2:4], 16) + 0.114 * int(hx[4:6], 16) < 180:
                    srgb.set("val", "FFFDF7")
        if sh.has_text_frame and norm(sh.text_frame.text):
            txt = norm(sh.text_frame.text)
            rgb = RGBColor(0x64, 0x74, 0x8B) if txt == "02" else RGBColor(0x1E, 0x29, 0x3B) if sh.top < Cm(1.8) else RGBColor(0x47, 0x55, 0x69) if sh.top < Cm(3.2) else RGBColor(0x1F, 0x29, 0x37)
            for para in sh.text_frame.paragraphs:
                for run in para.runs:
                    if (run.text or "").strip():
                        run.font.color.rgb = rgb
                for bu in para._p.findall(f".//{{{A_NS}}}buClr/{{{A_NS}}}srgbClr"):
                    bu.set("val", "1F2937")

    # Slide 3: add 12 cm wide classroom blackboard image on the right; keep objective widths untouched
    p3 = s3.shapes.add_picture(io.BytesIO(img3[0]["blob"]), Cm(21.0), Cm(4.0), width=Cm(12.0))
    h3 = p3.height / EMU_CM
    p3.top = Cm(max(0.4, min(19.05 - h3 - 0.4, (3.4 + 17.6 - h3) / 2.0)))

    # Slide 4: swap left-right layout (image left, header + divider + body text right)
    s4 = slides[3]
    for sh in s4.shapes:
        if sh._element.tag.endswith("}pic"):
            sh.left = Cm(1.905)
        elif sh.has_text_frame and norm(sh.text_frame.text) == "04":
            continue
        elif sh.top < Cm(3.6):
            sh.left = Cm(18.0)
            sh.width = min(sh.width, Cm(33.5) - sh.left)
        else:
            sh.left += Cm(18.0 - 2.159)
            sh.width = min(sh.width, Cm(33.5) - sh.left)

    # Slide 5: add 2 comic strip images in largest non-overlapping blank region
    s5 = slides[4]
    s5_boxes = [box_cm(s) for s in s5.shapes if box_cm(s) is not None]
    min_yr = min((b[1] for b in s5_boxes if b[2] > 18.0 and b[1] > 1.0), default=5.0)
    max_yb = max((b[3] for b in s5_boxes if b[1] < 17.0), default=15.5)
    best = None
    r1, r2 = img5[0]["w"] / img5[0]["h"], img5[1]["w"] / img5[1]["h"]
    for x0, y0, x1, y1 in ((18.0, 0.45, 33.2, min_yr - 0.2), (2.6, max_yb + 0.18, 30.8, 18.85)):
        aw, ah, gap = x1 - x0, y1 - y0, 0.6
        if ah <= 1.2 or aw <= 4.0:
            continue
        h = min(ah, (aw - gap) / (r1 + r2))
        w1, w2 = h * r1, h * r2
        lx1 = x0 + (aw - (w1 + gap + w2)) / 2.0
        b_a, b_b = (lx1, y0 + (ah - h) / 2, lx1 + w1, y0 + (ah + h) / 2), (lx1 + w1 + gap, y0 + (ah - h) / 2, lx1 + w1 + gap + w2, y0 + (ah + h) / 2)
        if not any(overlaps(b_a, eb) or overlaps(b_b, eb) for eb in s5_boxes):
            if best is None or h > best[0]:
                best = (h, b_a, b_b)
    for im_info, bx in zip(img5, (best[1], best[2])):
        s5.shapes.add_picture(io.BytesIO(im_info["blob"]), Cm(bx[0]), Cm(bx[1]), width=Cm(bx[2] - bx[0]))

    # Slide 6: delete phrases after "→" and add 2 horizontal lines (6.5 cm) per row
    s6 = slides[5]
    arrow_tops = []
    for sh in s6.shapes:
        if sh.has_text_frame and "→" in sh.text_frame.text:
            set_single_text(sh, "→")
            sh.width = Cm(1.0)
            arrow_tops.append(sh.top / EMU_CM)
    for yt in sorted(arrow_tops):
        for dy in (0.30, 0.90):
            ln = s6.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Cm(25.3), Cm(yt + dy), Cm(31.8), Cm(yt + dy))
            ln.line.color.rgb = RGBColor(0x47, 0x55, 0x69)
            ln.line.width = Pt(1.25)

    # Slides 8 & 9: 8 distinct entrance animations in click-triggered subtitle->content order
    s8_ids = pair_sub_content(slides[7], ("Speech bubble", "Caption", "Sound effect", "Thought bubble"))
    set_click_entr_animations(slides[7], list(zip(s8_ids, ENTR_8)))
    s9_ids = pair_sub_content(slides[8], ("Caption", "Speech bubble", "Thought bubble", "Sound effect"))
    set_click_entr_animations(slides[8], list(zip(s9_ids, ENTR_8)))

    # Slide 10: replace old content with new title + 20 cm centered story curve image below title
    s10 = slides[9]
    set_cream_bg(s10)
    title10 = min((s for s in s10.shapes if s.has_text_frame and norm(s.text_frame.text)), key=lambda s: s.top)
    pn10 = next((s for s in s10.shapes if s.has_text_frame and norm(s.text_frame.text) == "10"), None)
    div10 = next((s for s in s10.shapes if s.height == 0 and s.top < Cm(3.6)), None)
    keep10 = {s.shape_id for s in (title10, pn10, div10) if s is not None}
    for sh in list(s10.shapes):
        if sh.shape_id not in keep10:
            sh._element.getparent().remove(sh._element)
    set_single_text(title10, "Match five stages of the story with frames")
    title10.width = Cm(26.0)
    if title10.text_frame.paragraphs[0].runs:
        title10.text_frame.paragraphs[0].runs[0].font.size = Pt(25)
    p10 = s10.shapes.add_picture(io.BytesIO(img10[0]["blob"]), (prs.slide_width - Cm(20.0)) // 2, Cm(4.0), width=Cm(20.0))
    h10 = p10.height / EMU_CM
    p10.top = Cm(max(3.6, min(19.05 - h10 - 0.3, (3.6 + 18.3 - h10) / 2.0)))

    # Slide 11: uniform click-triggered entrance animation on all 6 speech bubbles (excluding title)
    s11 = slides[10]
    bub11 = sorted(
        [s for s in s11.shapes if s.has_text_frame and norm(s.text_frame.text) and s.top >= Cm(3.5) and norm(s.text_frame.text) != "11"],
        key=lambda s: (s.top, s.left),
    )
    set_click_entr_animations(s11, [(s.shape_id, ENTR_8[0]) for s in bub11])

    # Slide 16: delete bottom-right image (and any empty frame at that location)
    s16 = slides[15]
    for sh in list(s16.shapes):
        b = box_cm(sh)
        if sh._element.tag.endswith("}pic") or (b and not (sh.has_text_frame and norm(sh.text_frame.text)) and 20.0 <= b[0] <= 23.0 and 12.0 <= b[1] <= 15.0):
            sh._element.getparent().remove(sh._element)

    # All 18 slides: 18 distinct ECMA-376 slide transitions
    for sld, tr_tag in zip(slides, TRANS_18):
        for ch in list(sld._element):
            if ch.tag.split("}")[-1] == "transition" or any(e.tag.split("}")[-1] == "transition" for e in ch.iter()):
                sld._element.remove(ch)
        insert_sld_child(sld._element, etree.fromstring(f'<p:transition xmlns:p="{P_NS}" spd="med"><p:{tr_tag}/></p:transition>'), "transition")

    if out_path.lower().endswith(".pptx"):
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        dst = out_path
    else:
        os.makedirs(out_path, exist_ok=True)
        dst = os.path.join(out_path, pptx_name)
    prs.save(dst)


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
