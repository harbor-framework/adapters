#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for OfficeVal task 061.

Template ambiguities documented:
1. Cover right-side target box: Following the reference layout bounds, the two 1.60:1
   rounded-rectangle images from "品牌宣言" are scaled proportionally to 5.12 x 3.20 cm
   (x = 61.5%..96.5% width, top = 40.9% height) with centered 20pt-bold titles and 14pt
   single-line subtitles underneath, while keeping all original Slide 1 shapes intact.
2. Team carousel animation: The video effect is realized as 5 consecutive "教学团队介绍"
   slides with 3-tier symmetric heights (12.00 / 13.85 / 15.70 cm at 58.5% vertical center),
   inward-increasing z-order (center card on top), cyclic 1-step left shifts of the 5 cards,
   0s auto-advance on all 5 slides, and 2.0s Morph (p159:morph) transitions on slides 2-5.
"""

import copy
import os
import re
import sys
from lxml import etree
from pptx import Presentation

A_URI = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_URI = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_URI = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MC_URI = "http://schemas.openxmlformats.org/markup-compatibility/2006"
P14_URI = "http://schemas.microsoft.com/office/powerpoint/2010/main"
P159_URI = "http://schemas.microsoft.com/office/powerpoint/2015/09/main"
A_NS, P_NS, R_NS = f"{{{A_URI}}}", f"{{{P_URI}}}", f"{{{R_URI}}}"
EMU_CM = 360000


def _norm(text):
    return re.sub(r"\s+", "", text or "")


def _remap_rels(root, src_part, dst_part):
    if src_part is dst_part:
        return
    for el in root.iter():
        for k, v in list(el.attrib.items()):
            if k.startswith(R_NS) and v in src_part.rels:
                rel = src_part.rels[v]
                nrid = (
                    dst_part.relate_to(rel.target_ref, rel.reltype, is_external=True)
                    if rel.is_external
                    else dst_part.relate_to(rel.target_part, rel.reltype)
                )
                el.set(k, nrid)


def _max_id(slide_el):
    return max(
        (
            int(e.get("id"))
            for e in slide_el.iter()
            if e.tag.endswith("}cNvPr") and (e.get("id") or "").isdigit()
        ),
        default=1,
    )


def _reid(el, next_id):
    for e in el.iter():
        if e.tag.endswith("}cNvPr"):
            e.set("id", str(next_id))
            next_id += 1
    return next_id


def _set_xfrm(el, x, y, cx, cy):
    sp_pr = el.find(f"{P_NS}spPr")
    xfrm = sp_pr.find(f"{A_NS}xfrm") if sp_pr is not None else el.find(f".//{A_NS}xfrm")
    xfrm.find(f"{A_NS}off").attrib.update(
        {"x": str(int(round(x))), "y": str(int(round(y)))}
    )
    xfrm.find(f"{A_NS}ext").attrib.update(
        {"cx": str(int(round(cx))), "cy": str(int(round(cy)))}
    )


def _extract_cards(sl):
    cs = sorted(
        [
            sh
            for sh in sl.shapes
            if sh.shape_type == 13
            and (sh.height or 0) > 10 * EMU_CM
            and (sh.width or 0) < 16 * EMU_CM
        ],
        key=lambda s: s.left or 0,
    )
    out = [(copy.deepcopy(sh._element), sl.part, sh.width / sh.height) for sh in cs]
    for sh in cs:
        sl.shapes._spTree.remove(sh._element)
    return out


def _delete_slide(prs, target_slide):
    sld_ids = prs.slides._sldIdLst
    idx = next(i for i, s in enumerate(prs.slides) if s.part is target_slide.part)
    sid_el = sld_ids[idx]
    sid_val = sid_el.get("id")
    prs.part.drop_rel(sid_el.get(f"{R_NS}id"))
    sld_ids.remove(sid_el)
    for e in [
        x
        for x in prs._element.iter()
        if x.tag.endswith("}sldId") and x.get("id") == sid_val
    ]:
        e.getparent().remove(e)


def solve(in_dir="/workspace/input", out_dir="/workspace/output"):
    pref = os.path.join(in_dir, "星市静默回声教育科技有限公司简介.pptx")
    if os.path.isfile(pref):
        in_path = pref
    else:
        cands = sorted(
            f
            for f in os.listdir(in_dir)
            if f.lower().endswith(".pptx") and not f.startswith("~$")
        )
        in_path = os.path.join(in_dir, cands[0])

    prs = Presentation(in_path)
    s_cover = prs.slides[0]
    by_txt = lambda kw: next(
        sl
        for sl in prs.slides
        if any(_norm(sh.text_frame.text) == kw for sh in sl.shapes if sh.has_text_frame)
    )
    s_decl, s_team, s_supp = (
        by_txt("品牌宣言"),
        by_txt("教学团队介绍"),
        by_txt("学习支持团队介绍"),
    )

    # 1. Migrate 2 rounded-rect images and 4 caption textboxes from "品牌宣言" to Slide 1
    decl_imgs = sorted(
        [
            sh
            for sh in s_decl.shapes
            if (
                sh.shape_type == 13
                or sh._element.find(f".//{A_NS}blipFill/{A_NS}blip") is not None
            )
            and 1500000 <= (sh.width or 0) <= 8000000
        ],
        key=lambda s: s.left or 0,
    )
    decl_txts = {
        _norm(sh.text_frame.text): sh for sh in s_decl.shapes if sh.has_text_frame
    }
    nid = _max_id(s_cover._element) + 1

    for src_sh, x_cm in zip(decl_imgs[:2], (20.83, 27.55)):
        el = copy.deepcopy(src_sh._element)
        _remap_rels(el, s_decl.part, s_cover.part)
        if src_sh.shape_type != 13:
            pg = el.find(f".//{A_NS}prstGeom")
            if pg is not None:
                pg.set("prst", "roundRect")
        _set_xfrm(el, x_cm * EMU_CM, 7.80 * EMU_CM, 5.12 * EMU_CM, 3.20 * EMU_CM)
        nid = _reid(el, nid)
        s_cover.shapes._spTree.append(el)

    txt_specs = (
        ("持续精进", 20.83, 11.75, 5.12, 1.05, "2000", "1"),
        ("学习成长与迭代创新", 20.83, 12.85, 5.12, 0.90, "1400", "0"),
        ("实践见效", 27.21, 11.75, 5.80, 1.05, "2000", "1"),
        ("把方法落实到课堂与服务", 27.21, 12.85, 5.80, 0.90, "1400", "0"),
    )
    for txt, x_cm, y_cm, w_cm, h_cm, sz, bold in txt_specs:
        el = copy.deepcopy(decl_txts[txt]._element)
        _remap_rels(el, s_decl.part, s_cover.part)
        _set_xfrm(el, x_cm * EMU_CM, y_cm * EMU_CM, w_cm * EMU_CM, h_cm * EMU_CM)
        txb = el.find(f"{P_NS}txBody")
        bp = txb.find(f"{A_NS}bodyPr")
        bp.attrib.update(
            {
                "wrap": "none",
                "lIns": "0",
                "rIns": "0",
                "tIns": "0",
                "bIns": "0",
                "anchor": "ctr",
            }
        )
        for ch in [c for c in bp if c.tag.endswith(("AutoFit", "Autofit"))]:
            bp.remove(ch)
        src_rpr = txb.find(f".//{A_NS}r/{A_NS}rPr")
        if src_rpr is None:
            src_rpr = txb.find(f".//{A_NS}defRPr")
        rpr = (
            copy.deepcopy(src_rpr)
            if src_rpr is not None
            else etree.Element(f"{A_NS}rPr", lang="zh-CN")
        )
        rpr.tag = f"{A_NS}rPr"
        rpr.attrib.update({"sz": sz, "b": bold})
        src_ppr = txb.find(f"{A_NS}p/{A_NS}pPr")
        ppr = (
            copy.deepcopy(src_ppr)
            if src_ppr is not None
            else etree.Element(f"{A_NS}pPr")
        )
        ppr.set("algn", "ctr")
        for p in txb.findall(f"{A_NS}p"):
            txb.remove(p)
        p_el = etree.SubElement(txb, f"{A_NS}p")
        p_el.append(ppr)
        r_el = etree.SubElement(p_el, f"{A_NS}r")
        r_el.append(rpr)
        etree.SubElement(r_el, f"{A_NS}t").text = txt
        nid = _reid(el, nid)
        s_cover.shapes._spTree.append(el)

    # 2. Gather 5 teacher cards from Slide 7 & Slide 8 and build 5-slide Morph carousel
    cards = _extract_cards(s_team) + _extract_cards(s_supp)
    for ch in [
        c
        for c in s_team._element
        if c.tag.split("}")[-1] in ("transition", "timing", "AlternateContent")
    ]:
        s_team._element.remove(ch)

    sld_ids = prs.slides._sldIdLst
    s7_idx = next(i for i, s in enumerate(prs.slides) if s.part is s_team.part)
    s7_sid = sld_ids[s7_idx]
    team_slides, new_sids = [s_team], []
    for _ in range(4):
        ns = prs.slides.add_slide(s_team.slide_layout)
        new_sids.append(sld_ids[-1])
        for ch in list(ns._element):
            ns._element.remove(ch)
        for ch in s_team._element:
            c_ch = copy.deepcopy(ch)
            _remap_rels(c_ch, s_team.part, ns.part)
            ns._element.append(c_ch)
        team_slides.append(ns)
    for off, n_sid in enumerate(new_sids, 1):
        sld_ids.insert(s7_idx + off, n_sid)
    for sec in [
        e
        for e in prs._element.iter()
        if e is not s7_sid
        and e.tag.endswith("}sldId")
        and e.get("id") == s7_sid.get("id")
    ]:
        par, pos = sec.getparent(), list(sec.getparent()).index(sec)
        for off, n_sid in enumerate(new_sids, 1):
            par.insert(pos + off, etree.Element(sec.tag, id=n_sid.get("id")))

    slots = (
        (6.1333, 12.00),
        (11.1333, 13.85),
        (16.9333, 15.70),
        (22.7333, 13.85),
        (27.7333, 12.00),
    )
    for k, sl in enumerate(team_slides):
        snid = _max_id(sl._element) + 1
        order = [(k + s) % 5 for s in range(5)]
        for s in (0, 4, 1, 3, 2):
            c_idx = order[s]
            tpl_el, tpl_part, orig_ar = cards[c_idx]
            h_emu = round(slots[s][1] * EMU_CM)
            w_emu = round(h_emu * min(0.575, max(0.545, orig_ar)))
            pic_el = copy.deepcopy(tpl_el)
            _remap_rels(pic_el, tpl_part, sl.part)
            _set_xfrm(
                pic_el,
                round(slots[s][0] * EMU_CM) - w_emu // 2,
                round(11.15 * EMU_CM) - h_emu // 2,
                w_emu,
                h_emu,
            )
            snid = _reid(pic_el, snid)
            cnv = pic_el.find(f"{P_NS}nvPicPr/{P_NS}cNvPr")
            if cnv is not None:
                cnv.set("name", f"!!Card_{c_idx + 1}")
            # add_slide caches the initial empty shape tree. Cloning the source cSld
            # replaces that tree, so append to the shape tree currently in the package.
            sptree = sl._element.find(f"{P_NS}cSld/{P_NS}spTree")
            sptree.append(pic_el)

        tr = (
            etree.fromstring(
                f'<p:transition xmlns:p="{P_URI}" advClick="1" advTm="0"/>'
            )
            if k == 0
            else etree.fromstring(
                f'<mc:AlternateContent xmlns:mc="{MC_URI}" xmlns:p="{P_URI}" '
                f'xmlns:p14="{P14_URI}" xmlns:p159="{P159_URI}">'
                f'<mc:Choice Requires="p159"><p:transition spd="slow" p14:dur="2000" advClick="1" advTm="0">'
                f'<p159:morph option="byObject"/></p:transition></mc:Choice>'
                f'<mc:Fallback><p:transition spd="slow" p14:dur="2000" advClick="1" advTm="0">'
                f"<p:fade/></p:transition></mc:Fallback></mc:AlternateContent>"
            )
        )
        ins = max(
            (
                i + 1
                for i, c in enumerate(sl._element)
                if c.tag in (f"{P_NS}cSld", f"{P_NS}clrMapOvr")
            ),
            default=0,
        )
        sl._element.insert(ins, tr)

    # 3. Delete original "学习支持团队介绍" and "品牌宣言" slides
    _delete_slide(prs, s_supp)
    _delete_slide(prs, s_decl)

    os.makedirs(out_dir, exist_ok=True)
    prs.save(os.path.join(out_dir, os.path.basename(in_path)))


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
