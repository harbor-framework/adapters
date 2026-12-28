#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Template ambiguities documented:
# 1. Source PDF is 1024x576 pt (14.222x8.0 in) while source PPTX is 960x540 pt (13.333x7.5 in);
#    both are 16:9, so the merged deck uses 14.222x8.0 in (13004800x7315200 EMU) and scales PPTX slides by 16/15.
# 2. "浅蓝色" (light blue) unified across all 25 slides: #EEF6FD slide backgrounds, #F7FBFF-#C2DFF8 light-blue
#    surface fills behind text, #3B82C4-#D2E7FB blue vector accents, and #0F3557-#2C6291 dark-blue text (>=4.6:1 contrast),
#    with sequential page numbers 1-25 across the merged deck.

import colorsys, copy, os, re, shutil, subprocess, sys, tempfile
from lxml import etree
from pptx import Presentation
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu

NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
TW, TH = 13004800, 7315200
FILL_TAGS = {"noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill"}
PUNCT = set("　 \t\r\n·、，。；：？！“”‘’（）()《》〈〉【】[]{},.;:?!|｜/\\-—–~•*\"'")
PRESET_HEX = {"black": "000000", "white": "FFFFFF", "gray": "808080", "grey": "808080", "silver": "C0C0C0", "blue": "0000FF", "navy": "000080"}


def norm(s):
    return "".join(c for c in (s or "") if c not in PUNCT)


def rel_lum(hv):
    rgb = [int(hv[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def resolve_hex(el, scheme, cmap):
    if el is None:
        return None
    ln = etree.QName(el).localname
    if ln == "srgbClr":
        hv = (el.get("val") or "").upper()
    elif ln == "schemeClr":
        s = el.get("val") or ""
        hv = scheme.get(cmap.get(s, s), "")
    elif ln == "sysClr":
        hv = (el.get("lastClr") or "000000").upper()
    elif ln == "prstClr":
        hv = PRESET_HEX.get((el.get("val") or "").lower(), "808080")
    else:
        return None
    if not re.fullmatch(r"[0-9A-F]{6}", hv):
        return None
    h, l, s = colorsys.rgb_to_hls(*(int(hv[i : i + 2], 16) / 255.0 for i in (0, 2, 4)))
    for ch in el:
        cln, v = etree.QName(ch).localname, ch.get("val") or ""
        if v.isdigit():
            f = int(v) / 100000.0
            l = l * f if cln in ("lumMod", "shade") else (l + f if cln == "lumOff" else (1.0 - (1.0 - l) * f if cln == "tint" else l))
    return "%02X%02X%02X" % tuple(int(round(c * 255)) for c in colorsys.hls_to_rgb(h, max(0.0, min(1.0, l)), s))


def slide_scheme(slide):
    scheme, cmap = {}, {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2", "phClr": "accent1"}
    master = slide.slide_layout.slide_master
    cm = master._element.find(f"{{{NS_P}}}clrMap")
    if cm is not None:
        cmap.update(cm.attrib)
    for rel in master.part.rels.values():
        if not rel.is_external and rel.reltype.endswith("/theme"):
            for cs in etree.fromstring(rel.target_part.blob).iter(f"{{{NS_A}}}clrScheme"):
                for ch in cs:
                    sr, sy = ch.find(f"{{{NS_A}}}srgbClr"), ch.find(f"{{{NS_A}}}sysClr")
                    scheme[etree.QName(ch).localname] = (sr.get("val") if sr is not None else (sy.get("lastClr", "") if sy is not None else "")).upper()
                break
    return scheme, cmap


def put_fill(parent, hex_val, after_tags):
    for ch in list(parent):
        if etree.QName(ch).localname in FILL_TAGS:
            parent.remove(ch)
    node = etree.Element(f"{{{NS_A}}}{'noFill' if hex_val is None else 'solidFill'}")
    if hex_val is not None:
        etree.SubElement(node, f"{{{NS_A}}}srgbClr", val=hex_val)
    idx = max([i + 1 for i, ch in enumerate(parent) if etree.QName(ch).localname in after_tags] or [0])
    parent.insert(idx, node)


def iter_sp_boxes(container, tx=0.0, ty=0.0, sx=1.0, sy=1.0):
    for ch in list(container):
        ln = etree.QName(ch).localname
        if ln == "sp":
            xf = ch.find(f"{{{NS_P}}}spPr/{{{NS_A}}}xfrm")
            off, ext = (xf.find(f"{{{NS_A}}}off"), xf.find(f"{{{NS_A}}}ext")) if xf is not None else (None, None)
            x, y = (int(off.get("x", "0")), int(off.get("y", "0"))) if off is not None else (0, 0)
            cx, cy = (int(ext.get("cx", "0")), int(ext.get("cy", "0"))) if ext is not None else (0, 0)
            yield ch, (tx + x * sx, ty + y * sy, cx * sx, cy * sy)
        elif ln == "grpSp":
            xf = ch.find(f"{{{NS_P}}}grpSpPr/{{{NS_A}}}xfrm")
            if xf is None:
                yield from iter_sp_boxes(ch, tx, ty, sx, sy)
            else:
                off, ext, coff, cext = (xf.find(f"{{{NS_A}}}{k}") for k in ("off", "ext", "chOff", "chExt"))
                gx = tx + (int(off.get("x", "0")) if off is not None else 0) * sx
                gy = ty + (int(off.get("y", "0")) if off is not None else 0) * sy
                gcx = (int(ext.get("cx", "0")) if ext is not None else 0) * sx
                gcy = (int(ext.get("cy", "0")) if ext is not None else 0) * sy
                cx0, cy0 = (int(coff.get("x", "0")), int(coff.get("y", "0"))) if coff is not None else (0, 0)
                ccx, ccy = (int(cext.get("cx", "1")), int(cext.get("cy", "1"))) if cext is not None else (1, 1)
                nsx, nsy = (gcx / ccx if ccx else sx), (gcy / ccy if ccy else sy)
                yield from iter_sp_boxes(ch, gx - cx0 * nsx, gy - cy0 * nsy, nsx, nsy)


def scale_child(el, kx, ky):
    if abs(kx - 1.0) < 1e-6 and abs(ky - 1.0) < 1e-6:
        return
    km, ln = (kx + ky) / 2.0, etree.QName(el).localname
    xf = el.find(f"{{{NS_P}}}grpSpPr/{{{NS_A}}}xfrm") if ln == "grpSp" else (el.find(f"{{{NS_P}}}xfrm") if ln == "graphicFrame" else el.find(f"{{{NS_P}}}spPr/{{{NS_A}}}xfrm"))
    if xf is not None:
        for sub, ax, ay in (("off", "x", "y"), ("ext", "cx", "cy")):
            nd = xf.find(f"{{{NS_A}}}{sub}")
            if nd is not None:
                if nd.get(ax): nd.set(ax, str(int(round(int(nd.get(ax)) * kx))))
                if nd.get(ay): nd.set(ay, str(int(round(int(nd.get(ay)) * ky))))
    if ln != "grpSp":
        for path in el.findall(f".//{{{NS_A}}}custGeom/{{{NS_A}}}pathLst/{{{NS_A}}}path"):
            if path.get("w") is None:
                for pt in path.iter(f"{{{NS_A}}}pt"):
                    if pt.get("x", "").lstrip("-").isdigit(): pt.set("x", str(int(round(int(pt.get("x")) * kx))))
                    if pt.get("y", "").lstrip("-").isdigit(): pt.set("y", str(int(round(int(pt.get("y")) * ky))))
    for lne in el.iter(f"{{{NS_A}}}ln"):
        if (lne.get("w") or "").isdigit(): lne.set("w", str(int(round(int(lne.get("w")) * km))))
    for bp in el.iter(f"{{{NS_A}}}bodyPr"):
        for a, k in (("lIns", kx), ("rIns", kx), ("tIns", ky), ("bIns", ky)):
            if (bp.get(a) or "").lstrip("-").isdigit(): bp.set(a, str(int(round(int(bp.get(a)) * k))))
    for tag in ("rPr", "defRPr", "endParaRPr"):
        for rp in el.iter(f"{{{NS_A}}}{tag}"):
            if (rp.get("sz") or "").isdigit(): rp.set("sz", str(int(round(int(rp.get("sz")) * km))))


def pdf_to_pptx(pdf_path, tmp_dir):
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    prof = f"-env:UserInstallation=file://{os.path.join(tmp_dir, 'lo_prof')}"
    stem = os.path.splitext(os.path.basename(pdf_path))[0]
    out_pptx = os.path.join(tmp_dir, f"{stem}.pptx")
    for flt in ("impress_pdf_Import", "impress_pdf_import"):
        subprocess.run([soffice, "--headless", prof, f"--infilter={flt}", "--convert-to", "pptx", "--outdir", tmp_dir, pdf_path], check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
        if os.path.isfile(out_pptx):
            return out_pptx
        subprocess.run([soffice, "--headless", prof, f"--infilter={flt}", "--convert-to", "odp", "--outdir", tmp_dir, pdf_path], check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
        odp = os.path.join(tmp_dir, f"{stem}.odp")
        if os.path.isfile(odp):
            subprocess.run([soffice, "--headless", prof, "--convert-to", "pptx", "--outdir", tmp_dir, odp], check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
            if os.path.isfile(out_pptx):
                return out_pptx
    raise RuntimeError("LibreOffice failed to convert PDF to PPTX")


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    pdfs = sorted(f for f in os.listdir(in_dir) if f.lower().endswith(".pdf") and not f.startswith("~$"))
    pptxs = sorted(f for f in os.listdir(in_dir) if f.lower().endswith(".pptx") and not f.startswith("~$"))
    pdf_in = os.path.join(in_dir, next((f for f in pdfs if "应急" in f), pdfs[0]))
    ppt_in = os.path.join(in_dir, next((f for f in pptxs if "调度" in f), pptxs[0]))

    with tempfile.TemporaryDirectory() as tmp_dir:
        pdf_prs = Presentation(pdf_to_pptx(pdf_in, tmp_dir))
        agt_prs = Presentation(ppt_in)
        out_prs = Presentation()
        out_prs.slide_width, out_prs.slide_height = Emu(TW), Emu(TH)
        blank = next((ly for ly in out_prs.slide_layouts if len(ly.placeholders) == 0), out_prs.slide_layouts[-1])
        for rel in blank.slide_master.part.rels.values():
            if not rel.is_external and rel.reltype.endswith("/theme"):
                th = etree.fromstring(rel.target_part.blob)
                pal = {"dk1": "0F3557", "lt1": "EEF6FD", "dk2": "1D4E78", "lt2": "E5F1FC", "accent1": "3B82C4", "accent2": "5A9BD5", "accent3": "2C6291", "accent4": "7FB3E6", "accent5": "1E568C", "accent6": "8BBBE8", "hlink": "2C6291", "folHlink": "1D4E78"}
                for cs in th.iter(f"{{{NS_A}}}clrScheme"):
                    for ch in cs:
                        ln = etree.QName(ch).localname
                        if ln in pal:
                            for c in list(ch): ch.remove(c)
                            etree.SubElement(ch, f"{{{NS_A}}}srgbClr", val=pal[ln])
                rel.target_part._blob = etree.tostring(th, xml_declaration=True, encoding="UTF-8", standalone=True)

        plan = ([(pdf_prs, i, "pdf", i + 1) for i in range(8)]
                + [(agt_prs, i, "ppt", i + 1) for i in range(len(agt_prs.slides)) if (i + 1) not in {13, 16, 18}]
                + [(pdf_prs, i, "pdf", i + 1) for i in range(8, len(pdf_prs.slides))])

        for idx1, (src_prs, s_idx, kind, orig_pg) in enumerate(plan, 1):
            src_sl = src_prs.slides[s_idx]
            scheme, cmap = slide_scheme(src_sl)
            kx, ky = TW / float(src_prs.slide_width), TH / float(src_prs.slide_height)
            dst_sl = out_prs.slides.add_slide(blank)
            csld = dst_sl._element.find(f"{{{NS_P}}}cSld")
            for old_bg in csld.findall(f"{{{NS_P}}}bg"): csld.remove(old_bg)
            bg = etree.Element(f"{{{NS_P}}}bg")
            bgp = etree.SubElement(bg, f"{{{NS_P}}}bgPr")
            put_fill(bgp, "EEF6FD", set())
            etree.SubElement(bgp, f"{{{NS_A}}}effectLst")
            csld.insert(0, bg)

            dst_tree = csld.find(f"{{{NS_P}}}spTree")
            for ch in list(src_sl._element.find(f"{{{NS_P}}}cSld/{{{NS_P}}}spTree")):
                if etree.QName(ch).localname in ("nvGrpSpPr", "grpSpPr"):
                    continue
                cp = copy.deepcopy(ch)
                for ph in list(cp.iter(f"{{{NS_P}}}ph")): ph.getparent().remove(ph)
                for tag in (f"{{{NS_A}}}hlinkClick", f"{{{NS_A}}}hlinkMouseOver", f"{{{NS_P}}}extLst", f"{{{NS_P}}}custDataLst"):
                    for nd in list(cp.iter(tag)): nd.getparent().remove(nd)
                scale_child(cp, kx, ky)
                dst_tree.append(cp)

            if any(dst_tree.iter(f"{{{NS_P}}}pic")):
                raise RuntimeError("Expected editable vector shapes on each supplied slide")

            for fld in list(dst_tree.iter(f"{{{NS_A}}}fld")):
                par, r = fld.getparent(), etree.Element(f"{{{NS_A}}}r")
                rpr, ft = fld.find(f"{{{NS_A}}}rPr"), fld.find(f"{{{NS_A}}}t")
                r.append(copy.deepcopy(rpr) if rpr is not None else etree.Element(f"{{{NS_A}}}rPr"))
                etree.SubElement(r, f"{{{NS_A}}}t").text = ft.text if ft is not None and ft.text else ""
                par.insert(par.index(fld), r); par.remove(fld)

            seen_txt = []
            for sp, box in list(iter_sp_boxes(dst_tree)):
                nt = norm("".join(t.text or "" for t in sp.iter(f"{{{NS_A}}}t")))
                if nt and any(nt == pt and abs(box[0] - pb[0]) < 91440 and abs(box[1] - pb[1]) < 91440 for pt, pb in seen_txt):
                    sp.getparent().remove(sp)
                elif nt:
                    seen_txt.append((nt, box))

            for sp, box in list(iter_sp_boxes(dst_tree)):
                if box[1] > TH * 0.80:
                    raw = "".join(t.text or "" for t in sp.iter(f"{{{NS_A}}}t")).strip()
                    if re.fullmatch(rf"0?{orig_pg}(\s*/\s*\d+)?", raw):
                        ts = list(sp.iter(f"{{{NS_A}}}t"))
                        ts[0].text = str(idx1)
                        for extra in ts[1:]: extra.text = ""
                        bp = sp.find(f"{{{NS_P}}}txBody/{{{NS_A}}}bodyPr")
                        if bp is not None: bp.set("wrap", "none")
                    elif re.search(rf"\s0?{orig_pg}$", raw):
                        ts = [t for t in sp.iter(f"{{{NS_A}}}t") if (t.text or "").strip()]
                        if ts: ts[-1].text = re.sub(rf"(^|\s)0?{orig_pg}\s*$", rf"\g<1>{idx1}", ts[-1].text)
            if not any(re.fullmatch(rf"0?{idx1}", ("".join(t.text or "" for t in sp.iter(f"{{{NS_A}}}t"))).strip()) or re.search(rf"\s0?{idx1}$", ("".join(t.text or "" for t in sp.iter(f"{{{NS_A}}}t"))).strip()) for sp, _ in iter_sp_boxes(dst_tree)):
                tb = dst_sl.shapes.add_textbox(Emu(12100000), Emu(6920000), Emu(650000), Emu(280000))
                p = tb.text_frame.paragraphs[0]; p.alignment = PP_ALIGN.RIGHT; p.add_run().text = str(idx1)

            sp_boxes = list(iter_sp_boxes(dst_tree))
            txt_boxes = [b for sp, b in sp_boxes if norm("".join(t.text or "" for t in sp.iter(f"{{{NS_A}}}t")))]

            for sp, (gx, gy, gcx, gcy) in sp_boxes:
                spPr = sp.find(f"{{{NS_P}}}spPr")
                own_txt = norm("".join(t.text or "" for t in sp.iter(f"{{{NS_A}}}t")))
                has_fill, orig_lum = False, 0.90
                if spPr is not None and spPr.find(f"{{{NS_A}}}noFill") is None:
                    sf, gf = spPr.find(f"{{{NS_A}}}solidFill"), spPr.find(f"{{{NS_A}}}gradFill")
                    if sf is not None:
                        has_fill = True
                        hv = resolve_hex(sf[0], scheme, cmap) if len(sf) else None
                        orig_lum = rel_lum(hv) if hv else 0.85
                    elif gf is not None or spPr.find(f"{{{NS_A}}}pattFill") is not None or spPr.find(f"{{{NS_A}}}blipFill") is not None:
                        has_fill = True
                        gs = gf.find(f".//{{{NS_A}}}gs") if gf is not None else None
                        hv = resolve_hex(gs[0], scheme, cmap) if gs is not None and len(gs) else None
                        orig_lum = rel_lum(hv) if hv else 0.85
                    else:
                        fref = sp.find(f"{{{NS_P}}}style/{{{NS_A}}}fillRef")
                        if fref is not None and (fref.get("idx") or "0") != "0":
                            has_fill = True
                            hv = resolve_hex(fref[0], scheme, cmap) if len(fref) else None
                            orig_lum = rel_lum(hv) if hv else 0.80
                if spPr is not None:
                    if not has_fill:
                        put_fill(spPr, None, {"xfrm", "custGeom", "prstGeom"})
                    elif gcx >= TW * 0.88 and gcy >= TH * 0.88:
                        put_fill(spPr, "EEF6FD", {"xfrm", "custGeom", "prstGeom"})
                    else:
                        over_txt = bool(own_txt) or gcx > TW * 0.14 or gcy > TH * 0.14 or any(min(gx + gcx, bx + bcx) > max(gx, bx) and min(gy + gcy, by + bcy) > max(gy, by) for bx, by, bcx, bcy in txt_boxes)
                        if over_txt:
                            fv = "F7FBFF" if orig_lum >= 0.90 else ("E5F1FC" if orig_lum >= 0.70 else ("D2E7FB" if orig_lum >= 0.40 else "C2DFF8"))
                        else:
                            fv = "F7FBFF" if orig_lum >= 0.90 else ("D2E7FB" if orig_lum >= 0.65 else ("7FB3E6" if orig_lum >= 0.35 else "3B82C4"))
                        put_fill(spPr, fv, {"xfrm", "custGeom", "prstGeom"})

                txb = sp.find(f"{{{NS_P}}}txBody")
                if txb is not None:
                    if kind == "pdf" and not has_fill:
                        bp = txb.find(f"{{{NS_A}}}bodyPr")
                        if bp is not None:
                            bp.set("wrap", "none")
                            for ins in ("lIns", "tIns", "rIns", "bIns"): bp.set(ins, "0")
                    for p_el in txb.findall(f"{{{NS_A}}}p"):
                        for r_el in p_el.findall(f"{{{NS_A}}}r"):
                            rpr = r_el.find(f"{{{NS_A}}}rPr")
                            if rpr is None:
                                rpr = etree.Element(f"{{{NS_A}}}rPr"); r_el.insert(0, rpr)
                            dpr = p_el.find(f"{{{NS_A}}}pPr/{{{NS_A}}}defRPr")
                            lpr = txb.find(f"{{{NS_A}}}lstStyle/{{{NS_A}}}lvl1pPr/{{{NS_A}}}defRPr")
                            sz = int(rpr.get("sz")) if (rpr.get("sz") or "").isdigit() else (int(dpr.get("sz")) if dpr is not None and (dpr.get("sz") or "").isdigit() else (int(lpr.get("sz")) if lpr is not None and (lpr.get("sz") or "").isdigit() else 1200))
                            if (kind == "pdf" or len(own_txt) >= 8) and sz < 1050:
                                sz = 1050
                            rpr.set("sz", str(sz))
                            tlum = 0.10
                            for nd in (rpr, dpr, sp.find(f"{{{NS_P}}}style/{{{NS_A}}}fontRef")):
                                if nd is not None:
                                    c_el = nd[0] if etree.QName(nd).localname == "fontRef" and len(nd) else (nd.find(f"{{{NS_A}}}solidFill")[0] if nd.find(f"{{{NS_A}}}solidFill") is not None and len(nd.find(f"{{{NS_A}}}solidFill")) else None)
                                    hv = resolve_hex(c_el, scheme, cmap)
                                    if hv: tlum = rel_lum(hv); break
                            tc = "0F3557" if (sz >= 2000 or rpr.get("b") == "1" or tlum < 0.25 or tlum > 0.75) else ("1D4E78" if tlum < 0.50 else "2C6291")
                            put_fill(rpr, tc, {"ln"})

            for lne in dst_tree.iter(f"{{{NS_A}}}ln"):
                if lne.find(f"{{{NS_A}}}noFill") is None:
                    sf = lne.find(f"{{{NS_A}}}solidFill")
                    hv = resolve_hex(sf[0], scheme, cmap) if sf is not None and len(sf) else None
                    ll = rel_lum(hv) if hv else 0.45
                    put_fill(lne, "3B82C4" if ll < 0.35 else ("6FA8DC" if ll < 0.80 else "9CC5EA"), set())
            for st in dst_tree.iter(f"{{{NS_P}}}style"):
                for rn, hv in (("lnRef", "6FA8DC"), ("fillRef", "E5F1FC"), ("effectRef", "CBE3FA"), ("fontRef", "0F3557")):
                    rf = st.find(f"{{{NS_A}}}{rn}")
                    if rf is not None:
                        for c in list(rf): rf.remove(c)
                        etree.SubElement(rf, f"{{{NS_A}}}srgbClr", val=hv)
            for tc_el in dst_tree.iter(f"{{{NS_A}}}tc"):
                tcp = tc_el.find(f"{{{NS_A}}}tcPr")
                if tcp is not None: put_fill(tcp, "F7FBFF", {"lnL", "lnR", "lnT", "lnB", "lnTlToBr", "lnBlToTr", "cell3D"})
                for rpr in tc_el.iter(f"{{{NS_A}}}rPr"): put_fill(rpr, "0F3557", {"ln"})
            for el in dst_tree.iter():
                for k in [k for k in el.attrib if k.startswith(f"{{{NS_R}}}")]: del el.attrib[k]
            for cid, cnv in enumerate(dst_sl._element.iter(f"{{{NS_P}}}cNvPr"), 1):
                cnv.set("id", str(cid))

        out_prs.save(os.path.join(out_dir, "应急有线人工通信保障网与综合调度坐席系统操作介绍.pptx"))


if __name__ == "__main__":
    main()
