#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Restyle 呼吸项目课件.pptx using the design system of 医疗服务收费指引.pptx.

Template ambiguities resolved:
1. Top-left brand header ("澄和" + "医疗中心" in template) uses the source deck's institution split
   identically (first 2 chars in the 109D9B pill + remainder in the 667987 sub-label) on the 36
   standard pages, and is omitted on section dividers (slides 3, 8) and closing slide (slide 39).
2. Section markers ("Part 1" / "Part 2") retain exact original wording styled as compact Arial pills.
3. Source artwork is kept inside template white roundRect frames rather than copying template photos.
"""
import os, re, sys, shutil, zipfile, tempfile, subprocess, unicodedata
from copy import deepcopy
from lxml import etree

NS_P, NS_A, NS_R = ("http://schemas.openxmlformats.org/presentationml/2006/main",
                    "http://schemas.openxmlformats.org/drawingml/2006/main",
                    "http://schemas.openxmlformats.org/officeDocument/2006/relationships")
NS = {"p": NS_P, "a": NS_A, "r": NS_R}
EMU, WS_RE = 914400, re.compile(r"[\s\u3000\xa0]+")
LIGHT_BGS = ("F4FBFA", "FFFDF7", "F8FBF7", "F5FBFA")
emu, norm = lambda v: int(round(v * EMU)), lambda s: WS_RE.sub("", s or "")

def _join(base, tgt):
    if tgt.startswith("/"): return tgt[1:]
    ps = [p for p in base.split("/") if p]
    for s in tgt.split("/"):
        if s == "..": ps = ps[:-1]
        elif s not in ("", "."): ps.append(s)
    return "/".join(ps)

def _srgb(parent, hex_val):
    etree.SubElement(etree.SubElement(parent, f"{{{NS_A}}}solidFill"), f"{{{NS_A}}}srgbClr", val=hex_val)

def _set_sppr(spPr, x, y, w, h, prst="rect", fill=None, line=None, lw=12700, adj=None, keep_geom=False):
    oxf = spPr.find("./a:xfrm", NS)
    attrs = {k: oxf.get(k) for k in ("rot", "flipH", "flipV") if keep_geom and oxf is not None and oxf.get(k)}
    ogeom = deepcopy(spPr.find("./a:prstGeom", NS) or spPr.find("./a:custGeom", NS)) if keep_geom else None
    spPr.clear()
    xf = etree.SubElement(spPr, f"{{{NS_A}}}xfrm", **attrs)
    etree.SubElement(xf, f"{{{NS_A}}}off", x=str(emu(x)), y=str(emu(y)))
    etree.SubElement(xf, f"{{{NS_A}}}ext", cx=str(emu(max(w, 0.0))), cy=str(emu(max(h, 0.0))))
    if ogeom is not None: spPr.append(ogeom)
    else:
        av = etree.SubElement(etree.SubElement(spPr, f"{{{NS_A}}}prstGeom", prst=prst), f"{{{NS_A}}}avLst")
        if adj is not None: etree.SubElement(av, f"{{{NS_A}}}gd", name="adj", fmla=f"val {adj}")
    _srgb(spPr, fill) if fill else etree.SubElement(spPr, f"{{{NS_A}}}noFill")
    ln = etree.SubElement(spPr, f"{{{NS_A}}}ln", **({"w": str(lw)} if line else {}))
    _srgb(ln, line) if line else etree.SubElement(ln, f"{{{NS_A}}}noFill")

def _rpr(sz, bold, clr):
    r = etree.Element(f"{{{NS_A}}}rPr", lang="zh-CN", sz=str(int(round(sz * 100))), b="1" if bold else "0", dirty="0")
    _srgb(r, clr)
    etree.SubElement(r, f"{{{NS_A}}}latin", typeface="Arial")
    etree.SubElement(r, f"{{{NS_A}}}ea", typeface="Microsoft YaHei")
    return r

def _mk_sp(name, x, y, w, h, prst="rect", fill=None, line=None, adj=None, text=None, sz=9.8, bold=False, clr="667987", algn="l", anchor="ctr"):
    sp = etree.Element(f"{{{NS_P}}}sp")
    nv = etree.SubElement(sp, f"{{{NS_P}}}nvSpPr")
    etree.SubElement(nv, f"{{{NS_P}}}cNvPr", id="2", name=name)
    etree.SubElement(nv, f"{{{NS_P}}}cNvSpPr")
    etree.SubElement(nv, f"{{{NS_P}}}nvPr")
    _set_sppr(etree.SubElement(sp, f"{{{NS_P}}}spPr"), x, y, w, h, prst=prst, fill=fill, line=line, adj=adj)
    tx = etree.SubElement(sp, f"{{{NS_P}}}txBody")
    etree.SubElement(etree.SubElement(tx, f"{{{NS_A}}}bodyPr", wrap="square", rtlCol="0", anchor=anchor,
                                      lIns="36576", tIns="18288", rIns="36576", bIns="18288"), f"{{{NS_A}}}noAutofit")
    etree.SubElement(tx, f"{{{NS_A}}}lstStyle")
    for ln_txt in (text.split("\n") if text is not None else [None]):
        p = etree.SubElement(tx, f"{{{NS_A}}}p")
        if ln_txt is None: etree.SubElement(p, f"{{{NS_A}}}endParaRPr", lang="zh-CN"); continue
        etree.SubElement(p, f"{{{NS_A}}}pPr", algn=algn)
        run = etree.SubElement(p, f"{{{NS_A}}}r")
        run.append(_rpr(sz, bold, clr))
        etree.SubElement(run, f"{{{NS_A}}}t").text = ln_txt
    return sp

def _mk_line(name, x, y, w, clr, lw=9525):
    cxn = etree.Element(f"{{{NS_P}}}cxnSp")
    nv = etree.SubElement(cxn, f"{{{NS_P}}}nvCxnSpPr")
    etree.SubElement(nv, f"{{{NS_P}}}cNvPr", id="2", name=name)
    etree.SubElement(nv, f"{{{NS_P}}}cNvCxnSpPr"); etree.SubElement(nv, f"{{{NS_P}}}nvPr")
    _set_sppr(etree.SubElement(cxn, f"{{{NS_P}}}spPr"), x, y, w, 0.0, prst="line", line=clr, lw=lw)
    return cxn

def _scheme_dict(theme_el):
    out = {}
    for el in (theme_el.find("./a:themeElements/a:clrScheme", NS) if theme_el is not None else []):
        s, y = el.find("./a:srgbClr", NS), el.find("./a:sysClr", NS)
        out[el.tag.rsplit("}", 1)[-1]] = ((s.get("val") if s is not None else y.get("lastClr") if y is not None else "") or "").upper()
    out.update({"bg1": out.get("lt1", "FFFFFF"), "tx1": out.get("dk1", "000000"), "bg2": out.get("lt2", "F4FBFA"), "tx2": out.get("dk2", "143642")})
    return out

def _clr_val(holder, sch):
    if holder is None: return None
    s, c = holder.find("./a:srgbClr", NS), holder.find("./a:schemeClr", NS)
    return (s.get("val") or "").upper() if s is not None else sch.get(c.get("val") or "") if c is not None else None

def _slide_order(zf):
    pres = etree.fromstring(zf.read("ppt/presentation.xml"))
    rels = {r.get("Id"): _join("ppt", r.get("Target")) for r in etree.fromstring(zf.read("ppt/_rels/presentation.xml.rels"))}
    return pres, [rels[s.get(f"{{{NS_R}}}id")] for s in pres.findall("./p:sldIdLst/p:sldId", NS)]

def _flatten(node, xf=None):
    out = []
    for el in list(node):
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "grpSp":
            gxf = el.find("./p:grpSpPr/a:xfrm", NS)
            nxf = xf
            if gxf is not None:
                o, e, co, ce = gxf.find("./a:off", NS), gxf.find("./a:ext", NS), gxf.find("./a:chOff", NS), gxf.find("./a:chExt", NS)
                if None not in (o, e, co, ce):
                    sx, sy = int(e.get("cx")) / (int(ce.get("cx")) or 1), int(e.get("cy")) / (int(ce.get("cy")) or 1)
                    cur = (int(o.get("x")), int(o.get("y")), sx, sy, int(co.get("x")), int(co.get("y")))
                    nxf = cur if xf is None else (xf[0] + (cur[0] - xf[4]) * xf[2], xf[1] + (cur[1] - xf[5]) * xf[3], sx * xf[2], sy * xf[3], cur[4], cur[5])
            out.extend(_flatten(el, nxf)); node.remove(el)
        elif tag in ("sp", "pic", "cxnSp", "graphicFrame"):
            if xf is not None:
                xnode = el.find("./p:xfrm", NS) if tag == "graphicFrame" else el.find("./p:spPr/a:xfrm", NS)
                if xnode is not None and xnode.find("./a:off", NS) is not None:
                    o, e = xnode.find("./a:off", NS), xnode.find("./a:ext", NS)
                    o.set("x", str(int(round(xf[0] + (int(o.get("x")) - xf[4]) * xf[2]))))
                    o.set("y", str(int(round(xf[1] + (int(o.get("y")) - xf[5]) * xf[3]))))
                    e.set("cx", str(int(round(int(e.get("cx")) * xf[2])))); e.set("cy", str(int(round(int(e.get("cy")) * xf[3]))))
            out.append(el); node.remove(el)
    return out

def _inspect(el, sch):
    tag = el.tag.rsplit("}", 1)[-1]
    xf = el.find("./p:xfrm", NS) if tag == "graphicFrame" else el.find("./p:spPr/a:xfrm", NS)
    o, e = (xf.find("./a:off", NS), xf.find("./a:ext", NS)) if xf is not None else (None, None)
    rect = [int(o.get("x")) / EMU, int(o.get("y")) / EMU, int(e.get("cx")) / EMU, int(e.get("cy")) / EMU] if None not in (o, e) else [0, 0, 0, 0]
    spPr, sty = el.find("./p:spPr", NS), el.find("./p:style", NS)
    g = spPr.find("./a:prstGeom", NS) if spPr is not None else None
    fill = None if (spPr is not None and spPr.find("./a:noFill", NS) is not None) else (
        _clr_val(spPr.find("./a:solidFill", NS), sch) if spPr is not None and spPr.find("./a:solidFill", NS) is not None else
        _clr_val(sty.find("./a:fillRef", NS), sch) if sty is not None and (sty.find("./a:fillRef", NS) is not None and sty.find("./a:fillRef", NS).get("idx") != "0") else None)
    paras, tx = [], el.find("./p:txBody", NS)
    for p in (tx.findall("./a:p", NS) if tx is not None else []):
        pPr = p.find("./a:pPr", NS)
        dsz = int(pPr.find("./a:defRPr", NS).get("sz") or 0) / 100.0 if pPr is not None and pPr.find("./a:defRPr", NS) is not None else 0.0
        db = pPr.find("./a:defRPr", NS).get("b") == "1" if pPr is not None and pPr.find("./a:defRPr", NS) is not None else False
        ptxt, msz, mb = [], dsz, db
        for ch in p:
            if ch.tag.rsplit("}", 1)[-1] in ("r", "fld") and ch.find("./a:t", NS) is not None:
                ptxt.append(ch.find("./a:t", NS).text or "")
                rp = ch.find("./a:rPr", NS)
                if rp is not None and rp.get("sz"): msz = max(msz, int(rp.get("sz")) / 100.0)
                if rp is not None and rp.get("b") == "1": mb = True
        paras.append((p, "".join(ptxt), msz or 10.2, mb))
    raw = "".join(t for _, t, _, _ in paras)
    return {"el": el, "tag": tag, "r": rect, "prst": g.get("prst") if g is not None else None, "fill": fill, "paras": paras, "raw": raw, "ntext": norm(raw)}

def _restyle_tx(el, styles, algn=None, anchor=None, zero_ins=False):
    for st in el.findall("./p:style", NS): el.remove(st)
    tx = el.find("./p:txBody", NS)
    if tx is None: return
    bp = tx.find("./a:bodyPr", NS)
    if bp is not None:
        for ch in list(bp): bp.remove(ch)
        bp.set("wrap", "none" if zero_ins else "square")
        if anchor: bp.set("anchor", anchor)
        if zero_ins:
            for k in ("lIns", "tIns", "rIns", "bIns"): bp.set(k, "0")
        etree.SubElement(bp, f"{{{NS_A}}}noAutofit")
    ls = tx.find("./a:lstStyle", NS)
    if ls is not None: ls.clear()
    for (p, _, _, _), (sz, bold, clr) in zip(el.findall("./p:txBody/a:p", NS) and [(p, "", 0, False) for p in tx.findall("./a:p", NS)], styles):
        pPr = p.find("./a:pPr", NS) or etree.Element(f"{{{NS_A}}}pPr")
        if pPr.getparent() is None: p.insert(0, pPr)
        for d in pPr.findall("./a:defRPr", NS): pPr.remove(d)
        if algn: pPr.set("algn", algn)
        for ch in list(p):
            t = ch.tag.rsplit("}", 1)[-1]
            if t == "fld": ch.tag, _ = f"{{{NS_A}}}r", ch.attrib.clear(); t = "r"
            if t in ("r", "br"):
                for rp in ch.findall("./a:rPr", NS): ch.remove(rp)
                ch.insert(0, _rpr(sz, bold, clr))
            elif t == "endParaRPr":
                ch.attrib.clear(); ch.set("lang", "zh-CN"); ch.set("sz", str(int(round(sz * 100))))

def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    by_nfc = {unicodedata.normalize("NFC", f): os.path.join(in_dir, f) for f in os.listdir(in_dir)}
    src_path, tpl_path = by_nfc["呼吸项目课件.pptx"], by_nfc["医疗服务收费指引.pptx"]
    out_path = os.path.join(out_dir, "呼吸项目课件.pptx")

    with zipfile.ZipFile(tpl_path) as tzf:
        tpl_theme = etree.fromstring(tzf.read("ppt/theme/theme1.xml"))
        tpl_sch = _scheme_dict(tpl_theme)
        _, tpl_slides = _slide_order(tzf)
        tbgs = [_clr_val(etree.fromstring(tzf.read(p)).find("./p:cSld/p:bg/p:bgPr/a:solidFill", NS), tpl_sch) for p in tpl_slides]
    bgs = {"cover": tbgs[0] if tbgs[0] in LIGHT_BGS else "FFFDF7", "toc": tbgs[1] if tbgs[1] in LIGHT_BGS else "F4FBFA",
           "section": "143642", "content": tbgs[3] if len(tbgs) > 3 and tbgs[3] in LIGHT_BGS else "F8FBF7",
           "end": tbgs[4] if len(tbgs) > 4 and tbgs[4] in LIGHT_BGS else "F5FBFA"}
    if len({bgs["cover"], bgs["toc"], bgs["content"]}) < 2: bgs.update({"cover": "FFFDF7", "toc": "F4FBFA", "content": "F8FBF7"})

    with zipfile.ZipFile(src_path) as szf:
        files = {n: szf.read(n) for n in szf.namelist()}
        pres_el, slide_parts = _slide_order(szf)
    orig_sch = _scheme_dict(etree.fromstring(files["ppt/theme/theme1.xml"])) if "ppt/theme/theme1.xml" in files else {}
    sld_sz = pres_el.find("./p:sldSz", NS)
    cw, ch = int(sld_sz.get("cx")) / EMU, int(sld_sz.get("cy")) / EMU
    total = len(slide_parts)

    for n in list(files):
        if n.startswith("ppt/theme/theme") and n.endswith(".xml"):
            rt = etree.fromstring(files[n]); te = rt.find("./a:themeElements", NS)
            old_cs, new_cs = te.find("./a:clrScheme", NS), tpl_theme.find("./a:themeElements/a:clrScheme", NS)
            if old_cs is not None and new_cs is not None: te.replace(old_cs, deepcopy(new_cs))
            for fn in rt.findall(".//a:fontScheme/*", NS):
                for sub, face in (("latin", "Arial"), ("ea", "Microsoft YaHei")):
                    if fn.find(f"./a:{sub}", NS) is not None: fn.find(f"./a:{sub}", NS).set("typeface", face)
                for h in fn.findall('./a:font[@script="Hans"]', NS): h.set("typeface", "Microsoft YaHei")
            files[n] = etree.tostring(rt, xml_declaration=True, encoding="UTF-8", standalone=True)
        elif (n.startswith(("ppt/slideMasters/", "ppt/slideLayouts/")) or n == "ppt/presentation.xml") and n.endswith(".xml") and "/_rels/" not in n:
            rt = etree.fromstring(files[n])
            for lt in rt.findall(".//a:latin", NS): lt.set("typeface", "Arial")
            for ea in rt.findall(".//a:ea", NS): ea.set("typeface", "Microsoft YaHei")
            if n != "ppt/presentation.xml":
                csld = rt.find("./p:cSld", NS)
                if csld is not None and csld.find("./p:bg", NS) is not None: csld.remove(csld.find("./p:bg", NS))
                spt = rt.find("./p:cSld/p:spTree", NS)
                for sp in (list(spt) if spt is not None else []):
                    if sp.tag.rsplit("}", 1)[-1] in ("sp", "pic", "cxnSp") and sp.find(".//p:ph", NS) is None: spt.remove(sp)
            files[n] = etree.tostring(rt, xml_declaration=True, encoding="UTF-8", standalone=True)

    s1_shapes = [_inspect(e, orig_sch) for e in _flatten(deepcopy(etree.fromstring(files[slide_parts[0]])).find("./p:cSld/p:spTree", NS))]
    org_full = next((t.strip() for s in s1_shapes if s["r"][1] < 6.3 for _, t, _, _ in s["paras"] if "中心" in t or "瑞康" in t), "瑞康医疗价格管理中心")
    brand_pill, brand_sub = org_full[:2], org_full[2:]
    deck_footer = next((s["raw"].strip() for s in s1_shapes if s["r"][1] >= 6.3 and len(s["ntext"]) > 4), "呼吸系统诊疗收费项目合规解读")

    for idx, part in enumerate(slide_parts, start=1):
        root = etree.fromstring(files[part])
        root.set("showMasterSp", "0")
        csld, spt = root.find("./p:cSld", NS), root.find("./p:cSld/p:spTree", NS)
        for old_bg in csld.findall("./p:bg", NS): csld.remove(old_bg)
        kind = "cover" if idx == 1 else "toc" if idx == 2 else "section" if idx in (3, 8) else "end" if idx == total else "content"
        bg_el = etree.Element(f"{{{NS_P}}}bg"); bg_pr = etree.SubElement(bg_el, f"{{{NS_P}}}bgPr")
        _srgb(bg_pr, bgs[kind]); etree.SubElement(bg_pr, f"{{{NS_A}}}effectLst"); csld.insert(0, bg_el)

        items = [_inspect(e, orig_sch) for e in _flatten(spt)]
        pics = [it["el"] for it in items if it["tag"] == "pic"]
        ft_txt = next((it["raw"].strip() for it in items if it["r"][1] >= 6.3 and len(it["ntext"]) > 4), deck_footer)
        p_rows = [(it["r"][1], it["r"][0], sz, t.strip()) for it in items if it["r"][1] < 6.3
                  for _, t, sz, _ in it["paras"] if t.strip() and not (kind in ("section", "end") and norm(t) == norm(deck_footer))]
        p_rows.sort()

        def _frame(mod=False, dark=False):
            spt.append(_mk_sp("TopBar", 0, 0, cw, 0.16, fill="109D9B"))
            if mod and any(norm(item["raw"]) == norm(ft_txt) for item in items):
                footer_color = "DDEDEA" if dark else "667987"
                spt.append(_mk_sp("Footer", 0.65, 7.16, 6.90, 0.20,
                                  text=ft_txt, sz=7.0, clr=footer_color))
            if not mod:
                spt.append(_mk_line("BottomLine", 0.55, 7.10, 12.25, "109D9B"))
                spt.append(_mk_sp("BrandTag", 0.62, 0.45, 1.18, 0.42, prst="roundRect", fill="109D9B", adj=16667, text=brand_pill, sz=10.5, bold=True, clr="FFFFFF", algn="ctr"))
                spt.append(_mk_sp("BrandSub", 1.93, 0.50, 2.50, 0.30, text=brand_sub, sz=9.5, clr="667987"))
                spt.append(_mk_sp("Footer", 0.65, 7.16, 6.90, 0.20, text=ft_txt, sz=5.5, clr="667987"))
            spt.append(_mk_sp("PageNo", 11.85, 7.10, 0.90, 0.25, text=f"{idx:02d} / {total:02d}", sz=8.0, bold=True, clr="B5EFEA" if dark else "109D9B", algn="r"))

        if kind == "cover":
            ti = max(range(len(p_rows)), key=lambda k: p_rows[k][2])
            tag_t = p_rows[0][3] if ti > 0 else ""
            rest = [p_rows[k][3] for k in range(len(p_rows)) if k not in {ti, 0 if ti > 0 else -1}]
            org_t = next((t for t in rest if "中心" in t or "瑞康" in t), org_full)
            dt_t = next((t for t in rest if "20" in t or "年" in t), "")
            sub_t = "\n".join(t for t in rest if t not in (org_t, dt_t))
            if tag_t: spt.append(_mk_sp("CoverTag", 0.90, 1.15, 2.05, 0.36, prst="roundRect", fill="EBF6F5", adj=16667, text=tag_t, sz=10.5, bold=True, clr="109D9B", algn="ctr"))
            spt.append(_mk_sp("CoverTitle", 0.90, 1.68, 5.80, 1.40, text=p_rows[ti][3], sz=34.0, bold=True, clr="143642", anchor="t"))
            spt.append(_mk_sp("CoverSub", 0.92, 3.32, 5.60, 0.55, text=sub_t, sz=13.5, clr="667987", anchor="t"))
            spt.append(_mk_sp("CoverOrg", 0.92, 4.25, 2.35, 0.40, prst="roundRect", fill="FFFFFF", line="D3ECE8", adj=16667, text=org_t, sz=10.5, bold=True, clr="109D9B", algn="ctr"))
            if dt_t: spt.append(_mk_sp("CoverDate", 3.45, 4.25, 1.65, 0.40, prst="roundRect", fill="FFFFFF", line="D3ECE8", adj=16667, text=dt_t, sz=10.5, bold=True, clr="667987", algn="ctr"))
            spt.append(_mk_line("CoverRule", 0.92, 5.05, 4.20, "B7DCD7"))
            if pics:
                spt.append(_mk_sp("CoverImgCard", 7.05, 0.95, 5.45, 5.40, prst="roundRect", fill="FFFFFF", line="D3ECE8", adj=5000))
                _set_sppr(pics[0].find("./p:spPr", NS), 7.25, 1.15, 5.05, 5.00); spt.append(pics[0])
            _frame()
        elif kind == "section":
            part_t = next((r[3] for r in p_rows if re.match(r"(?i)^part\s*0?\d$", norm(r[3]))), f"Part {1 if idx == 3 else 2}")
            rem = [r for r in p_rows if r[3] != part_t]
            top_r = max(rem, key=lambda r: r[2])
            leads = "\n".join(r[3] for r in rem if r is not top_r)
            spt.append(_mk_sp("PartTag", 0.90, 1.25, 1.30, 0.44, prst="roundRect", fill="109D9B", adj=16667, text=part_t, sz=11.0, bold=True, clr="FFFFFF", algn="ctr"))
            spt.append(_mk_sp("SecTitle", 0.90, 2.05, 6.40, 1.20, text=top_r[3], sz=34.0, bold=True, clr="FFFFFF", anchor="t"))
            spt.append(_mk_sp("SecLead", 0.92, 3.45, 6.50, 0.75, text=leads, sz=13.5, clr="DDEDEA", anchor="t"))
            spt.append(_mk_line("SecRule", 0.92, 4.45, 4.80, "3CC7BE", lw=12700))
            if pics:
                spt.append(_mk_sp("SecImgCard", 7.55, 0.95, 4.95, 5.10, prst="roundRect", fill="FFFFFF", line="D3ECE8", adj=5000))
                _set_sppr(pics[0].find("./p:spPr", NS), 7.73, 1.13, 4.59, 4.74); spt.append(pics[0])
            _frame(mod=True, dark=True)
        elif kind == "end":
            thx = next((r[3] for r in p_rows if "感谢" in r[3]), p_rows[0][3])
            sig = next((r[3] for r in p_rows if r[3] != thx and ("中心" in r[3] or "瑞康" in r[3])), org_full)
            desc = "\n".join(r[3] for r in p_rows if r[3] not in (thx, sig))
            spt.append(_mk_sp("EndCard", 0.95, 1.15, 5.60, 4.78, prst="roundRect", fill="FFFFFF", line="D3ECE8", adj=5000))
            spt.append(_mk_sp("EndTitle", 1.25, 2.00, 5.00, 0.75, text=thx, sz=36.0, bold=True, clr="143642", algn="ctr"))
            spt.append(_mk_sp("EndSig", 1.25, 3.00, 5.00, 0.40, text=sig, sz=13.5, bold=True, clr="109D9B", algn="ctr"))
            spt.append(_mk_line("EndRule", 2.25, 3.60, 3.00, "B7DCD7"))
            spt.append(_mk_sp("EndDesc", 1.25, 3.95, 5.00, 0.65, text=desc, sz=12.0, clr="667987", algn="ctr"))
            if pics:
                spt.append(_mk_sp("EndImgCard", 7.05, 1.15, 5.30, 4.78, prst="roundRect", fill="FFFFFF", line="D3ECE8", adj=5000))
                _set_sppr(pics[0].find("./p:spPr", NS), 7.23, 1.33, 4.94, 4.42); spt.append(pics[0])
            _frame(mod=True)
        else:
            hdrs = sorted([it for it in items if it["ntext"] and it["fill"] is None and it["r"][2] >= 3.0 and it["r"][1] < 1.35], key=lambda x: x["r"][1])
            hdr_set, cards, decs, pics_gf, texts = set(id(x) for x in hdrs[:2]), [], [], [], []
            for it in items:
                if id(it) in hdr_set or (it["r"][1] >= 6.3 and (norm(it["raw"]) == norm(ft_txt) or re.match(r"^\d{1,2}$", it["ntext"]))): continue
                x, y, w, h = it["r"]
                if not it["ntext"] and it["tag"] not in ("pic", "graphicFrame"):
                    if w >= 1.5 and 0.40 <= h < 6.4 and y < 6.8: cards.append(it)
                    elif 1.7 <= y <= 6.8 and (it["tag"] == "cxnSp" or (it["prst"] or "").lower().endswith("arrow") or it["prst"] in ("chevron", "triangle", "line") or (h <= 0.05 and w >= 0.3)): decs.append(it)
                elif it["tag"] in ("pic", "graphicFrame"): pics_gf.append(it)
                else: texts.append(it)
            body = cards + decs + pics_gf + texts
            if body:
                my, mb = min(b["r"][1] for b in body), max(b["r"][1] + b["r"][3] for b in body)
                dy = max(0.0, 1.90 - my)
                sc = (6.88 - 1.90) / (mb - my) if (mb + dy > 6.88 and mb > my) else 1.0
                for b in body:
                    if my < 1.90 or mb > 6.88: b["r"][1] = (1.90 + (b["r"][1] - my) * sc) if sc < 1.0 else (b["r"][1] + dy); b["r"][3] *= sc
            for c in cards:
                _set_sppr(c["el"].find("./p:spPr", NS), *c["r"], prst="roundRect", fill="FFFFFF", line="D3ECE8", adj=5000)
                for st in c["el"].findall("./p:style", NS): c["el"].remove(st)
                spt.append(c["el"])
            for d in decs:
                is_ln = d["tag"] == "cxnSp" or d["r"][3] <= 0.04
                _set_sppr(d["el"].find("./p:spPr", NS), *d["r"], prst="line" if is_ln else (d["prst"] or "rightArrow"), fill=None if is_ln else "B7DCD7", line="B7DCD7" if is_ln else None, keep_geom=not is_ln)
                for st in d["el"].findall("./p:style", NS): d["el"].remove(st)
                spt.append(d["el"])
            for pg in pics_gf:
                x, y, w, h = pg["r"]
                if pg["tag"] == "pic":
                    if not any(c["r"][0] <= x + w / 2 <= c["r"][0] + c["r"][2] and c["r"][1] <= y + h / 2 <= c["r"][1] + c["r"][3] for c in cards):
                        spt.append(_mk_sp("ImgCard", max(0.55, x - 0.10), max(1.85, y - 0.10), w + 0.20, h + 0.20, prst="roundRect", fill="FFFFFF", line="D3ECE8", adj=5000))
                    _set_sppr(pg["el"].find("./p:spPr", NS), x, y, w, h)
                else:
                    xf = pg["el"].find("./p:xfrm", NS)
                    if xf is not None: xf.find("./a:off", NS).set("y", str(emu(y))); xf.find("./a:ext", NS).set("cy", str(emu(h)))
                    for tc in pg["el"].findall(".//a:tc", NS):
                        for r in tc.findall(".//a:r", NS):
                            for rp in r.findall("./a:rPr", NS): r.remove(rp)
                            r.insert(0, _rpr(9.8, False, "667987"))
                spt.append(pg["el"])
            if hdrs:
                _set_sppr(hdrs[0]["el"].find("./p:spPr", NS), 0.88, 0.92, 10.50, 0.46)
                _restyle_tx(hdrs[0]["el"], [(28.0 if kind == "toc" else 27.0, True, "143642")] * len(hdrs[0]["paras"]), algn="l", anchor="ctr"); spt.append(hdrs[0]["el"])
            if len(hdrs) > 1:
                _set_sppr(hdrs[1]["el"].find("./p:spPr", NS), 0.90, 1.44, 10.80, 0.30)
                _restyle_tx(hdrs[1]["el"], [(11.5, False, "667987")] * len(hdrs[1]["paras"]), algn="l", anchor="ctr"); spt.append(hdrs[1]["el"])
            badges = sorted([t for t in texts if t["r"][2] <= 0.8 and t["r"][3] <= 0.8 and re.match(r"^\d{1,2}$", t["ntext"])], key=lambda b: (round(b["r"][1], 1), b["r"][0]))
            b_map = {id(b): k for k, b in enumerate(badges)}
            seen_sub, sub_sz = 0, (15.0 if kind == "toc" else 14.5)
            for t in texts:
                x, y, w, h = t["r"]
                if id(t) in b_map:
                    d = min(max(min(w, h), 0.36), 0.56)
                    x, y, w, h = x + (w - d) / 2, y + (h - d) / 2, d, d
                    _set_sppr(t["el"].find("./p:spPr", NS), x, y, w, h, prst="roundRect" if t["prst"] == "roundRect" else "ellipse", fill=("109D9B", "F4A53A")[b_map[id(t)] % 2], adj=16667 if t["prst"] == "roundRect" else None)
                    _restyle_tx(t["el"], [(11.0, True, "FFFFFF")] * len(t["paras"]), algn="ctr", anchor="ctr", zero_ins=True)
                elif t["fill"] not in (None, "FFFFFF") and h <= 0.55 and w * h < 1.2 and len(t["ntext"]) <= 14:
                    _set_sppr(t["el"].find("./p:spPr", NS), x, y, w, h, prst="roundRect", fill="109D9B", adj=16667)
                    _restyle_tx(t["el"], [(10.5, True, "FFFFFF")] * len(t["paras"]), algn="ctr", anchor="ctr")
                else:
                    for c in cards:
                        cx0, cy0, cw0, ch0 = c["r"]
                        if w * h < cw0 * ch0 and cx0 <= x + w / 2 <= cx0 + cw0 and cy0 <= y + h / 2 <= cy0 + ch0:
                            x, y = max(x, cx0 + 0.04), max(y, cy0 + 0.04)
                            w = min(w, cx0 + cw0 - 0.04 - x)
                            h = max(min(h, cy0 + ch0 - 0.03 - y), min(0.22, cy0 + ch0 - 0.03 - y))
                    is_wcard = t["fill"] is not None and w * h >= 1.0
                    if is_wcard: cards.append({"r": [x, y, w, h]})
                    _set_sppr(t["el"].find("./p:spPr", NS), x, y, min(w, cw - 0.1 - x), min(h, 6.95 - y), prst="roundRect" if is_wcard else "rect", fill="FFFFFF" if is_wcard else None, line="D3ECE8" if is_wcard else None, adj=5000 if is_wcard else None)
                    p_st = []
                    for _, pt, osz, ob in t["paras"]:
                        pl = len(norm(pt))
                        if 1 <= pl <= 14 and not any(ch_c in pt for ch_c in "，。；：") and (osz >= 11.8 or ob):
                            p_st.append((sub_sz, True, "143642")); seen_sub += 1
                        else: p_st.append((9.8, False, "667987"))
                    _restyle_tx(t["el"], p_st, anchor="t")
                spt.append(t["el"])
            if kind == "content" and not seen_sub:
                cand = [t for t in texts if id(t) not in b_map and t["fill"] in (None, "FFFFFF") and 1 <= len(t["ntext"]) <= 14]
                if cand: _restyle_tx(cand[0]["el"], [(14.5, True, "143642")] + [(9.8, False, "667987")] * (len(cand[0]["paras"]) - 1), anchor="t")
            _frame()

        for cid, cnv in enumerate(spt.findall(".//p:cNvPr", NS), start=1): cnv.set("id", str(cid))
        files[part] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as ozf:
        for n, data in files.items(): ozf.writestr(n, data)
    if "docProps/thumbnail.jpeg" in files and shutil.which("soffice") and shutil.which("pdftoppm"):
        try:
            with tempfile.TemporaryDirectory() as td:
                subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", td, out_path], check=True, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                pdf = os.path.join(td, "呼吸项目课件.pdf")
                subprocess.run(["pdftoppm", "-jpeg", "-f", "1", "-l", "1", "-singlefile", "-scale-to-x", "320", pdf, os.path.join(td, "th")], check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                with open(os.path.join(td, "th.jpg"), "rb") as f: files["docProps/thumbnail.jpeg"] = f.read()
                with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as ozf:
                    for n, data in files.items(): ozf.writestr(n, data)
        except Exception:
            pass

if __name__ == "__main__":
    main()
