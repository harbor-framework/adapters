#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Animate the first slide with four material cards and fifteen clicks."""

import copy
import os
import re
import sys
from lxml import etree
from pptx import Presentation

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"p": P_NS, "a": A_NS, "r": R_NS}
PERSONS = ["洛克", "孟德斯鸠", "伏尔泰", "卢梭", "休谟", "亚当·斯密", "康德"]
CLAIMS = {
    "洛克": "自然权利｜政府同意", "孟德斯鸠": "分权制衡｜法律理性",
    "伏尔泰": "思想自由｜批判专制", "卢梭": "社会契约｜主权在民",
    "休谟": "经验主义｜理性边界", "亚当·斯密": "分工市场｜自由竞争",
    "康德": "独立思考｜自由自律",
}
AFTER_EA = {f"{{{A_NS}}}{k}" for k in ("cs", "sym", "rtl", "extLst")}
EA_OK = ("Microsoft YaHei", "MicrosoftYaHei", "Microsoft Yahei", "微软雅黑")


MATERIAL_PERSONS = ("孟德斯鸠", "伏尔泰", "卢梭", "康德")


def norm(s):
    return re.sub(r"\s+", "", s or "")


def emu(inches):
    return int(round(inches * 914400))


def insert_before_extlst(parent, child):
    ext = parent.find(f"{{{P_NS}}}extLst")
    parent.insert(list(parent).index(ext), child) if ext is not None else parent.append(child)


def iter_leaves(shapes, tf=None):
    for sp in shapes:
        l, t, w, h = sp.left, sp.top, sp.width, sp.height
        if tf:
            ox, oy, ex, ey, cx, cy, cw, ch = tf
            sx, sy = (ex / cw if cw else 1.0), (ey / ch if ch else 1.0)
            l, t, w, h = int(ox + (l - cx) * sx), int(oy + (t - cy) * sy), int(w * sx), int(h * sy)
        if sp.shape_type == 6:
            x = sp._element.find("./p:grpSpPr/a:xfrm", NS)
            co, ce = x.find("./a:chOff", NS), x.find("./a:chExt", NS)
            yield from iter_leaves(sp.shapes, (l, t, w, h, int(co.get("x")), int(co.get("y")), int(ce.get("cx")), int(ce.get("cy"))))
        else:
            yield sp, l, t, w, h


def prep_clone(el, box, new_id):
    el.find("./*/p:cNvPr", NS).set("id", str(new_id))
    xfrm = el.find("./p:spPr/a:xfrm", NS)
    off, ext = xfrm.find("./a:off", NS), xfrm.find("./a:ext", NS)
    off.set("x", str(box[0])), off.set("y", str(box[1]))
    ext.set("cx", str(box[2])), ext.set("cy", str(box[3]))
    for htag in ("hlinkClick", "hlinkHover", "hlinkMouseOver"):
        for h in el.findall(f".//a:{htag}", NS):
            h.getparent().remove(h)
    for r in el.findall(".//a:r", NS):
        if not "".join(t.text or "" for t in r.findall("./a:t", NS)).strip():
            continue
        rPr = r.find("./a:rPr", NS)
        if rPr is None:
            rPr = etree.Element(f"{{{A_NS}}}rPr")
            r.insert(0, rPr)
        ea = rPr.find("./a:ea", NS)
        if ea is None:
            idx = next((i for i, ch in enumerate(rPr) if ch.tag in AFTER_EA), len(rPr))
            rPr.insert(idx, etree.Element(f"{{{A_NS}}}ea", typeface="Microsoft YaHei"))
        elif (ea.get("typeface") or "") not in EA_OK:
            ea.set("typeface", "Microsoft YaHei")


def ensure_solid_fill(el, fallback_hex, opaque=False):
    pr = el.find("./p:spPr", NS)
    clr = pr.find("./a:solidFill/a:srgbClr", NS)
    if clr is not None:
        if opaque:
            for ch in [c for c in clr if c.tag.endswith("}alpha")]:
                clr.remove(ch)
        return
    for ftag in ("noFill", "solidFill", "gradFill", "pattFill"):
        fel = pr.find(f"./a:{ftag}", NS)
        if fel is not None:
            pr.remove(fel)
    sf = etree.Element(f"{{{A_NS}}}solidFill")
    etree.SubElement(sf, f"{{{A_NS}}}srgbClr", val=fallback_hex)
    prst = pr.find("./a:prstGeom", NS)
    pr.insert(list(pr).index(prst) + 1 if prst is not None else len(pr), sf)


def build_timing(steps_spec):
    tid = [0]
    def ntid():
        tid[0] += 1
        return str(tid[0])

    def add_set(parent, spid, delay, val):
        st_el = etree.SubElement(parent, f"{{{P_NS}}}set")
        bhvr = etree.SubElement(st_el, f"{{{P_NS}}}cBhvr")
        ctn = etree.SubElement(bhvr, f"{{{P_NS}}}cTn", id=ntid(), dur="1", fill="hold")
        etree.SubElement(etree.SubElement(ctn, f"{{{P_NS}}}stCondLst"), f"{{{P_NS}}}cond", delay=delay)
        etree.SubElement(etree.SubElement(bhvr, f"{{{P_NS}}}tgtEl"), f"{{{P_NS}}}spTgt", spid=str(spid))
        etree.SubElement(etree.SubElement(bhvr, f"{{{P_NS}}}attrNameLst"), f"{{{P_NS}}}attrName").text = "style.visibility"
        etree.SubElement(etree.SubElement(st_el, f"{{{P_NS}}}to"), f"{{{P_NS}}}strVal", val=val)

    def add_fade(parent, spid, trans):
        ae = etree.SubElement(parent, f"{{{P_NS}}}animEffect", transition=trans, filter="fade")
        bhvr = etree.SubElement(ae, f"{{{P_NS}}}cBhvr")
        etree.SubElement(bhvr, f"{{{P_NS}}}cTn", id=ntid(), dur="500")
        etree.SubElement(etree.SubElement(bhvr, f"{{{P_NS}}}tgtEl"), f"{{{P_NS}}}spTgt", spid=str(spid))

    timing = etree.Element(f"{{{P_NS}}}timing")
    r_ctn = etree.SubElement(etree.SubElement(etree.SubElement(timing, f"{{{P_NS}}}tnLst"), f"{{{P_NS}}}par"),
                             f"{{{P_NS}}}cTn", id=ntid(), dur="indefinite", restart="never", nodeType="tmRoot")
    seq = etree.SubElement(etree.SubElement(r_ctn, f"{{{P_NS}}}childTnLst"), f"{{{P_NS}}}seq", concurrent="1", nextAc="seek")
    s_ch = etree.SubElement(etree.SubElement(seq, f"{{{P_NS}}}cTn", id=ntid(), dur="indefinite", nodeType="mainSeq"), f"{{{P_NS}}}childTnLst")
    seen = []
    for actions in steps_spec:
        c_ctn = etree.SubElement(etree.SubElement(s_ch, f"{{{P_NS}}}par"), f"{{{P_NS}}}cTn", id=ntid(), fill="hold")
        etree.SubElement(etree.SubElement(c_ctn, f"{{{P_NS}}}stCondLst"), f"{{{P_NS}}}cond", delay="indefinite")
        g_ctn = etree.SubElement(etree.SubElement(etree.SubElement(c_ctn, f"{{{P_NS}}}childTnLst"), f"{{{P_NS}}}par"),
                                 f"{{{P_NS}}}cTn", id=ntid(), fill="hold")
        etree.SubElement(etree.SubElement(g_ctn, f"{{{P_NS}}}stCondLst"), f"{{{P_NS}}}cond", delay="0")
        g_ch = etree.SubElement(g_ctn, f"{{{P_NS}}}childTnLst")
        for j, (d, spid) in enumerate(actions):
            if spid not in seen:
                seen.append(spid)
            e_ctn = etree.SubElement(etree.SubElement(g_ch, f"{{{P_NS}}}par"), f"{{{P_NS}}}cTn", id=ntid(), presetID="10",
                                     presetClass=("entr" if d == "in" else "exit"), presetSubtype="0", fill="hold", grpId="0",
                                     nodeType=("clickEffect" if j == 0 else "withEffect"))
            etree.SubElement(etree.SubElement(e_ctn, f"{{{P_NS}}}stCondLst"), f"{{{P_NS}}}cond", delay="0")
            ech = etree.SubElement(e_ctn, f"{{{P_NS}}}childTnLst")
            (add_set(ech, spid, "0", "visible"), add_fade(ech, spid, "in")) if d == "in" else (add_fade(ech, spid, "out"), add_set(ech, spid, "499", "hidden"))
    for tag, evt in (("prevCondLst", "onPrev"), ("nextCondLst", "onNext")):
        cd = etree.SubElement(etree.SubElement(seq, f"{{{P_NS}}}{tag}"), f"{{{P_NS}}}cond", evt=evt, delay="0")
        etree.SubElement(etree.SubElement(cd, f"{{{P_NS}}}tgtEl"), f"{{{P_NS}}}sldTgt")
    bld = etree.SubElement(timing, f"{{{P_NS}}}bldLst")
    for spid in seen:
        etree.SubElement(bld, f"{{{P_NS}}}bldP", spid=str(spid), grpId="0")
    return timing


def solve(in_file, out_file):
    prs = Presentation(in_file)
    s1 = prs.slides[0]
    s1_leaves = list(iter_leaves(s1.shapes))
    pics = sorted((l, sp.shape_id) for sp, l, *_ in s1_leaves if sp._element.tag.endswith("}pic"))
    portrait_ids = {p: sid for p, (_, sid) in zip(PERSONS, pics)}
    claim_ids = {p: sp.shape_id for sp, *_ in s1_leaves if sp.has_text_frame
                 for p, cl in CLAIMS.items() if norm(sp.text_frame.text) == norm(cl)}

    def source_text(shape):
        return norm("".join(node.text or "" for node in shape._element.findall("./p:txBody//a:t", NS)))

    src_cards = {}
    for sl in list(prs.slides)[1:4]:
        for is_left in (True, False):
            items = [(sp, l, t, w, h) for sp, l, t, w, h in iter_leaves(sl.shapes)
                     if 1500000 <= t < 5900000 and ((l < 6000000) == is_left)]
            person = next(p for p in PERSONS[1:] if any(source_text(sp) == norm(p) for sp, *_ in items))
            parts = {}
            for sp, l, t, w, h in items:
                if sp._element.tag.endswith("}pic"):
                    parts["pic"] = sp
                else:
                    txt = source_text(sp)
                    key = (("bg" if h > 3000000 else "frame" if h > 1000000 else "bar" if h > 100000 else "line") if not txt
                           else ("bar_name" if t > 2500000 else "head_name") if txt == norm(person)
                           else "tag" if txt == "观点提炼" else "quote" if t > 4500000 else "identity" if t < 2400000 else "keypoints")
                    parts[key] = sp
            src_cards[person] = (sl, parts)

    gx, gy, gw, gh = emu(0.36), emu(1.32), emu(12.61), emu(2.60)
    fx, fy = emu(0.65), emu(1.48)
    layout = [
        ("bg", (gx, gy, gw, gh)), ("frame", (fx, fy, 1481328, 1664208)),
        ("pic", (fx + 32004, fy + 32004, 1417320, 1600200)), ("bar", (fx + 32004, fy + 1330452, 1417320, 301752)),
        ("bar_name", (fx + 77724, fy + 1399032, 1325880, 146304)), ("head_name", (emu(2.50), emu(1.42), 3566160, 274320)),
        ("identity", (emu(2.50), emu(1.73), emu(6.00), 237744)), ("tag", (emu(2.50), emu(2.01), 1097280, 219456)),
        ("keypoints", (emu(2.52), emu(2.27), emu(10.10), 950976)), ("line", (emu(0.685), emu(3.39), emu(11.94), 0)),
        ("quote", (emu(0.785), emu(3.45), emu(11.84), emu(0.42))),
    ]
    max_id = max(int(c.get("id", "0")) for c in s1._element.findall(".//p:cNvPr", NS))
    mat_ids = {}
    for person in MATERIAL_PERSONS:
        src_sl, parts = src_cards[person]
        max_id += 1
        grp_id = max_id
        mat_ids[person] = grp_id
        grp = etree.Element(f"{{{P_NS}}}grpSp")
        nv = etree.SubElement(grp, f"{{{P_NS}}}nvGrpSpPr")
        etree.SubElement(nv, f"{{{P_NS}}}cNvPr", id=str(grp_id), name=f"Material_{person}")
        etree.SubElement(nv, f"{{{P_NS}}}cNvGrpSpPr")
        etree.SubElement(nv, f"{{{P_NS}}}nvPr")
        xfrm = etree.SubElement(etree.SubElement(grp, f"{{{P_NS}}}grpSpPr"), f"{{{A_NS}}}xfrm")
        etree.SubElement(xfrm, f"{{{A_NS}}}off", x=str(gx), y=str(gy))
        etree.SubElement(xfrm, f"{{{A_NS}}}ext", cx=str(gw), cy=str(gh))
        etree.SubElement(xfrm, f"{{{A_NS}}}chOff", x=str(gx), y=str(gy))
        etree.SubElement(xfrm, f"{{{A_NS}}}chExt", cx=str(gw), cy=str(gh))
        for role, box in layout:
            max_id += 1
            el = copy.deepcopy(parts[role]._element)
            prep_clone(el, box, max_id)
            if role == "pic":
                blip = el.find(".//a:blip", NS)
                rel = src_sl.part.rels[blip.get(f"{{{R_NS}}}embed")]
                blip.set(f"{{{R_NS}}}embed", s1.part.relate_to(rel.target_part, rel.reltype))
            elif role == "bg":
                ensure_solid_fill(el, "F6EFE0", opaque=True)
                prst = el.find("./p:spPr/a:prstGeom", NS)
                if prst is not None and prst.get("prst") == "roundRect":
                    av = prst.find("./a:avLst", NS)
                    av = av if av is not None else etree.SubElement(prst, f"{{{A_NS}}}avLst")
                    av.clear()
                    etree.SubElement(av, f"{{{A_NS}}}gd", name="adj", fmla="val 4000")
            elif role == "bar":
                ensure_solid_fill(el, "000000", opaque=False)
            grp.append(el)
        insert_before_extlst(s1.shapes._spTree, grp)

    steps = [[("in", portrait_ids["洛克"]), ("in", claim_ids["洛克"])]]
    for person in PERSONS[1:]:
        if person in mat_ids:
            steps.extend([[("in", mat_ids[person])], [("out", mat_ids[person])]])
        steps.append([("in", portrait_ids[person]), ("in", claim_ids[person])])
    for old_tm in s1._element.findall("./p:timing", NS):
        s1._element.remove(old_tm)
    insert_before_extlst(s1._element, build_timing(steps))
    prs.save(out_file)


if __name__ == "__main__":
    in_arg = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_arg = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    if os.path.isfile(in_arg):
        in_path = in_arg
    else:
        cand = os.path.join(in_arg, "启蒙运动思想解放.pptx")
        in_path = cand if os.path.isfile(cand) else os.path.join(
            in_arg, sorted(f for f in os.listdir(in_arg) if f.lower().endswith(".pptx") and not f.startswith("~$"))[0]
        )
    if out_arg.lower().endswith(".pptx"):
        os.makedirs(os.path.dirname(os.path.abspath(out_arg)), exist_ok=True)
        out_path = out_arg
    else:
        os.makedirs(out_arg, exist_ok=True)
        out_path = os.path.join(out_arg, os.path.basename(in_path))
    solve(in_path, out_path)
