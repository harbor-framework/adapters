#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Template ambiguities in 毕业论文要求_星途理工大学.docx:
# 1. Item (七) states figure/table captions use 5号宋体 (10.5pt), whereas its sub-list specifies
#    table captions above tables use 小四号 (12pt) centered bold; we apply 宋体/TNR 小四号加粗居中单倍行距.
# 2. Item (三) shows bracketed abstract tags [目的][方法][结果][结论], while the input thesis uses
#    unbracketed 目的/方法/结果/结论 (and Objective/Methods/Results/Conclusion); existing tags are preserved.

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from docx import Document
from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn
from docx.shared import Cm
from lxml import etree

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
VML_SH = "{urn:schemas-microsoft-com:vml}shape"
TAIL_PUNCT = "。．.,，；;、!！?？:："
L1_SET = {
    "中英文缩略词表",
    "前言",
    "第一部分 多模态康复资料库构建",
    "第二部分 中医综合干预响应特征",
    "第三部分 疗效预测模型建立与解释",
    "讨论",
    "结论",
    "参考文献",
}
L2_SET = {
    "一、资料来源与研究设计",
    "二、变量清洗与质量控制",
    "三、统计方法与流程",
    "四、基线资料分析",
    "五、小结",
    "一、证候要素与干预路径",
    "二、疗效变化与阶段性表现",
    "三、亚组分析与安全性观察",
    "四、小结",
    "一、建模数据集与特征工程",
    "二、模型性能与校准评价",
    "三、关键变量解释与应用",
}


def norm(s):
    return re.sub(
        r"\s+",
        " ",
        (s or "").replace("\x0c", " ").replace("　", " ").replace("\xa0", " "),
    ).strip()


def nospace(s):
    return re.sub(r"\s+", "", s or "")


def p_text(p_el):
    return norm("".join(t.text or "" for t in p_el.iter(qn("w:t"))))


def has_draw(el):
    return (
        el.find(".//" + qn("w:drawing")) is not None
        or el.find(".//" + qn("w:pict")) is not None
    )


def w_el(tag, **kw):
    el = etree.Element(qn(f"w:{tag}"))
    for k, v in kw.items():
        el.set(qn(f"w:{k}"), str(v))
    return el


def set_rpr(r_el, ea="宋体", asc="Times New Roman", pt=12.0, bold=False):
    old = r_el.find(qn("w:rPr"))
    va = old.find(qn("w:vertAlign")) if old is not None else None
    if old is not None:
        r_el.remove(old)
    rPr = w_el("rPr")
    rPr.append(w_el("rFonts", ascii=asc, hAnsi=asc, eastAsia=ea, cs=asc))
    rPr.append(w_el("b") if bold else w_el("b", val=0))
    rPr.append(w_el("bCs") if bold else w_el("bCs", val=0))
    rPr.append(w_el("color", val="000000"))
    sz = int(round(pt * 2))
    rPr.extend([w_el("sz", val=sz), w_el("szCs", val=sz), w_el("u", val="none")])
    if va is not None:
        rPr.append(va)
    r_el.insert(0, rPr)


def fmt_para(
    p_el,
    ea="宋体",
    asc="Times New Roman",
    pt=12.0,
    bold=False,
    jc=None,
    line=360,
    indent2=False,
    pbb=False,
    sid=None,
    left=0,
    tabs=None,
):
    old = p_el.find(qn("w:pPr"))
    if old is not None:
        p_el.remove(old)
    pPr = w_el("pPr")
    if sid:
        pPr.append(w_el("pStyle", val=sid))
    if pbb:
        pPr.append(w_el("pageBreakBefore"))
    if tabs is not None:
        pPr.append(tabs)
    pPr.append(w_el("spacing", before=0, after=0, line=line, lineRule="auto"))
    pPr.append(
        w_el(
            "ind",
            left=left,
            right=0,
            firstLineChars=200 if indent2 else 0,
            firstLine=480 if indent2 else 0,
        )
    )
    if jc:
        pPr.append(w_el("jc", val=jc))
    p_el.insert(0, pPr)
    for r in p_el.iter(qn("w:r")):
        set_rpr(r, ea, asc, pt, bold)


def ensure_style(doc, aliases, def_id, def_name, ol=None):
    root = doc.styles.element
    used = {s.get(qn("w:styleId")) for s in root.findall(qn("w:style"))}
    st = next(
        (
            s
            for s in root.findall(qn("w:style"))
            if (s.get(qn("w:type")) in (None, "paragraph"))
            and (s.find(qn("w:name")) is not None)
            and (s.find(qn("w:name")).get(qn("w:val"), "").strip().lower() in aliases)
        ),
        None,
    )
    if st is None:
        sid = def_id if def_id not in used else def_id + "_x"
        st = w_el("style", type="paragraph", styleId=sid)
        st.append(w_el("name", val=def_name))
        root.append(st)
    pPr = st.find(qn("w:pPr"))
    if pPr is None:
        pPr = w_el("pPr")
        st.append(pPr)
    for x in list(pPr.findall(qn("w:outlineLvl"))):
        pPr.remove(x)
    if ol is not None:
        pPr.append(w_el("outlineLvl", val=ol))
    return st.get(qn("w:styleId"))


def make_inline(p_el):
    for anc in list(p_el.findall(f".//{{{WP_NS}}}anchor")):
        inl = etree.Element(
            f"{{{WP_NS}}}inline", distT="0", distB="0", distL="0", distR="0"
        )
        for tg in (
            f"{{{WP_NS}}}extent",
            f"{{{WP_NS}}}effectExtent",
            f"{{{WP_NS}}}docPr",
            f"{{{WP_NS}}}cNvGraphicFramePr",
            f"{{{A_NS}}}graphic",
        ):
            ch = anc.find(tg)
            if ch is not None:
                inl.append(ch)
        anc.getparent().replace(anc, inl)
    for ext in p_el.findall(f".//{{{WP_NS}}}extent"):
        cx, cy = int(ext.get("cx", "0")), int(ext.get("cy", "0"))
        if cx > 5580000:
            ext.set("cy", str(int(cy * 5580000 / cx)))
            ext.set("cx", "5580000")
    for sh in p_el.findall(f".//{VML_SH}"):
        if sh.get("style"):
            sh.set(
                "style",
                re.sub(
                    r"(?:position\s*:\s*absolute|(?:margin-)?(?:left|top)\s*:[^;]+)\s*;?",
                    "",
                    sh.get("style"),
                    flags=re.I,
                ),
            )
    if has_draw(p_el) and p_text(p_el):
        np = w_el("p")
        for r in [r for r in p_el.findall(qn("w:r")) if not has_draw(r)]:
            np.append(r)
        p_el.addnext(np)


def fmt_data_table(tbl_el, sid_norm):
    tp = tbl_el.find(qn("w:tblPr"))
    if tp is None:
        tp = w_el("tblPr")
    tw, tm, tl = (
        tp.find(qn("w:tblW")),
        tp.find(qn("w:tblCellMar")),
        tp.find(qn("w:tblLook")),
    )
    tp.clear()
    if tw is not None:
        tp.append(tw)
    tp.append(w_el("jc", val="center"))
    tb = w_el("tblBorders")
    tb.extend(
        [
            w_el("top", val="single", sz=12, space=0, color="000000"),
            w_el("left", val="none"),
            w_el("bottom", val="single", sz=12, space=0, color="000000"),
            w_el("right", val="none"),
            w_el("insideH", val="none"),
            w_el("insideV", val="none"),
        ]
    )
    tp.append(tb)
    for x in (tm, tl):
        if x is not None:
            tp.append(x)
    if tbl_el.find(qn("w:tblPr")) is None:
        tbl_el.insert(0, tp)
    rows = tbl_el.findall(qn("w:tr"))
    for ri, tr in enumerate(rows):
        for tc in tr.findall(qn("w:tc")):
            tcp = tc.find(qn("w:tcPr"))
            if tcp is None:
                tcp = w_el("tcPr")
            kept = [
                tcp.find(qn(k)) for k in ("w:tcW", "w:gridSpan", "w:hMerge", "w:vMerge")
            ]
            va = tcp.find(qn("w:vAlign"))
            tcp.clear()
            for x in kept:
                if x is not None:
                    tcp.append(x)
            cb = w_el("tcBorders")
            if ri == 0:
                cb.extend(
                    [
                        w_el("top", val="single", sz=12, space=0, color="000000"),
                        w_el("bottom", val="single", sz=6, space=0, color="000000"),
                        w_el("left", val="none"),
                        w_el("right", val="none"),
                    ]
                )
                tcp.append(cb)
            elif ri == len(rows) - 1:
                cb.extend(
                    [
                        w_el("bottom", val="single", sz=12, space=0, color="000000"),
                        w_el("left", val="none"),
                        w_el("right", val="none"),
                    ]
                )
                tcp.append(cb)
            if va is not None:
                tcp.append(va)
            if tc.find(qn("w:tcPr")) is None:
                tc.insert(0, tcp)
            for p in tc.findall(qn("w:p")):
                fmt_para(
                    p,
                    "宋体",
                    "Times New Roman",
                    10.5 if ri == 0 else 9.0,
                    ri == 0,
                    "center",
                    240,
                    sid=sid_norm,
                )


def mk_run(txt=None, ea="黑体", asc="黑体", pt=14.0, bold=False, extra=None):
    r = w_el("r")
    set_rpr(r, ea, asc, pt, bold)
    if txt is not None:
        t = w_el("t")
        t.set(XML_SPACE, "preserve")
        t.text = txt
        r.append(t)
    if extra is not None:
        r.append(extra)
    return r


def solve(in_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    cands = sorted(
        f
        for f in os.listdir(in_dir)
        if f.lower().endswith(".docx") and not f.startswith("~$")
    )
    src_name = (
        "冻结肩多模态康复研究.docx"
        if "冻结肩多模态康复研究.docx" in cands
        else next(f for f in cands if "要求" not in f)
    )
    out_path = os.path.join(out_dir, src_name)
    doc = Document(os.path.join(in_dir, src_name))
    body = doc.element.body

    for k in [k for k, r in doc.part.rels.items() if "comments" in r.target_ref]:
        del doc.part.rels[k]
    for tc in list(doc.settings.element.findall(qn("w:trackChanges"))):
        doc.settings.element.remove(tc)
    for sdt in list(body.findall(qn("w:sdt"))):
        sc = sdt.find(qn("w:sdtContent"))
        idx = body.index(sdt)
        for ch in list(sc) if sc is not None else []:
            body.insert(idx, ch)
            idx += 1
        body.remove(sdt)
    for ins in list(body.iter(qn("w:ins"))):
        par, idx = ins.getparent(), ins.getparent().index(ins)
        for ch in list(ins):
            par.insert(idx, ch)
            idx += 1
        par.remove(ins)
    for tg in (
        "w:del",
        "w:commentRangeStart",
        "w:commentRangeEnd",
        "w:commentReference",
        "w:proofErr",
    ):
        for el in list(body.iter(qn(tg))):
            el.getparent().remove(el)
    for br in list(body.iter(qn("w:br"))):
        if br.get(qn("w:type")) == "page":
            br.getparent().remove(br)
    for p in body.findall(qn("w:p")):
        pPr = p.find(qn("w:pPr"))
        if pPr is not None and pPr.find(qn("w:sectPr")) is not None:
            pPr.remove(pPr.find(qn("w:sectPr")))

    # Keep the bilingual cover, university marks and the six identification fields on one page.
    for element in list(body):
        if element.tag == qn("w:tbl"):
            break
        if (
            element.tag == qn("w:p")
            and not "".join(t.text or "" for t in element.iter(qn("w:t"))).strip()
        ):
            if all(
                element.find(".//" + qn(tag)) is None
                for tag in ("w:drawing", "w:pict", "w:object")
            ):
                body.remove(element)

    s_root = doc.styles.element
    for dd in list(s_root.findall(qn("w:docDefaults"))):
        s_root.remove(dd)
    dd, rpd, ppd, rd = (
        w_el("docDefaults"),
        w_el("rPrDefault"),
        w_el("pPrDefault"),
        w_el("r"),
    )
    set_rpr(rd, "宋体", "Times New Roman", 12.0, False)
    rpd.append(rd.find(qn("w:rPr")))
    dd.extend([rpd, ppd])
    s_root.insert(0, dd)
    for st in s_root.findall(qn("w:style")):
        pPr = st.find(qn("w:pPr"))
        if pPr is not None and pPr.find(qn("w:pBdr")) is not None:
            pPr.remove(pPr.find(qn("w:pBdr")))
    sid_norm = ensure_style(doc, {"normal", "正文"}, "Normal", "Normal")
    sid_h1 = ensure_style(doc, {"heading 1", "标题 1"}, "Heading1", "heading 1", 0)
    sid_h2 = ensure_style(doc, {"heading 2", "标题 2"}, "Heading2", "heading 2", 1)
    sid_t1 = ensure_style(doc, {"toc 1", "目录 1"}, "TOC1", "toc 1")
    sid_t2 = ensure_style(doc, {"toc 2", "目录 2"}, "TOC2", "toc 2")

    for p in list(body.findall(qn("w:p"))):
        if has_draw(p):
            make_inline(p)

    kids = [el for el in body if el.tag in (qn("w:p"), qn("w:tbl"))]
    abs_cn_el = next(
        el for el in kids if el.tag == qn("w:p") and p_text(el) == "中文摘要"
    )
    abbr_el = next(
        el for el in kids if el.tag == qn("w:p") and p_text(el) == "中英文缩略词表"
    )
    i_cn, i_ab = kids.index(abs_cn_el), kids.index(abbr_el)
    sec0_els, sec1_els, sec2_els = kids[:i_cn], kids[i_cn:i_ab], kids[i_ab:]

    for idx, el in enumerate(sec0_els):
        if el.tag == qn("w:tbl"):
            for tc in el.iter(qn("w:tc")):
                for p in tc.findall(qn("w:p")):
                    for r in p.iter(qn("w:r")):
                        set_rpr(r, "楷体", "Times New Roman", 18.0, False)
            continue
        t = p_text(el)
        if has_draw(el):
            fmt_para(el, jc="center", line=240, sid=sid_norm)
        elif t == "硕士学位论文":
            fmt_para(
                el, "黑体", "Times New Roman", 36.0, True, "center", 240, sid=sid_norm
            )
        elif t.startswith("基于多模态康复记录"):
            fmt_para(
                el, "楷体", "Times New Roman", 18.0, False, "center", 360, sid=sid_norm
            )
        elif t.startswith("A Multimodal Rehabilitation Record"):
            fmt_para(
                el,
                "Times New Roman",
                "Times New Roman",
                18.0,
                False,
                "center",
                360,
                sid=sid_norm,
            )
        elif t in ("星途理工大学研究生学位论文原创性声明", "学位论文版权使用授权书"):
            j = idx - 1
            while (
                j >= 0
                and sec0_els[j].tag == qn("w:p")
                and not p_text(sec0_els[j])
                and not has_draw(sec0_els[j])
            ):
                if sec0_els[j].getparent() is not None:
                    body.remove(sec0_els[j])
                j -= 1
            fmt_para(
                el,
                "黑体",
                "Times New Roman",
                18.0,
                True,
                "center",
                360,
                pbb=True,
                sid=sid_norm,
            )
        elif t:
            fmt_para(
                el,
                "宋体",
                "Times New Roman",
                12.0,
                False,
                line=360,
                indent2=t.startswith("本人")
                or t.startswith("本学位")
                or t.startswith("本声明"),
                sid=sid_norm,
            )
    j = len(sec0_els) - 1
    while (
        j >= 0
        and sec0_els[j].tag == qn("w:p")
        and not p_text(sec0_els[j])
        and not has_draw(sec0_els[j])
    ):
        if sec0_els[j].getparent() is not None:
            body.remove(sec0_els[j])
        j -= 1

    for el in list(sec1_els):
        if el.tag == qn("w:p") and not p_text(el) and not has_draw(el):
            body.remove(el)
            sec1_els.remove(el)
    in_en = False
    subj_words_p = None
    for el in sec1_els:
        t = p_text(el)
        if t == "中文摘要":
            fmt_para(
                el, "黑体", "Times New Roman", 14.0, False, "center", 360, sid=sid_norm
            )
        elif t == "ABSTRACT":
            in_en = True
            fmt_para(
                el,
                "Times New Roman",
                "Times New Roman",
                14.0,
                True,
                "center",
                360,
                pbb=True,
                sid=sid_norm,
            )
        elif not in_en and t.startswith("基于多模态康复记录"):
            fmt_para(
                el, "黑体", "Times New Roman", 14.0, False, "center", 360, sid=sid_norm
            )
        elif in_en and t.startswith("A Multimodal Rehabilitation Record"):
            fmt_para(
                el,
                "Times New Roman",
                "Times New Roman",
                14.0,
                True,
                "center",
                360,
                sid=sid_norm,
            )
        elif t.startswith("关键词"):
            bp = w_el("p")
            fmt_para(bp, line=360, sid=sid_norm)
            el.addprevious(bp)
            kw_body = re.sub(r"^关键词\s*[:：]?\s*", "", t).rstrip(TAIL_PUNCT)
            for ch in list(el):
                el.remove(ch)
            fmt_para(el, line=360, sid=sid_norm)
            el.extend(
                [
                    mk_run("关键词  ", "黑体", "Times New Roman", 14.0, False),
                    mk_run(kw_body, "宋体", "Times New Roman", 12.0, False),
                ]
            )
        elif t.startswith("Subject words"):
            bp = w_el("p")
            fmt_para(bp, line=360, sid=sid_norm)
            el.addprevious(bp)
            sw_body = re.sub(r"^Subject\s+words\s*[:：]?\s*", "", t).rstrip(TAIL_PUNCT)
            for ch in list(el):
                el.remove(ch)
            fmt_para(el, line=360, sid=sid_norm)
            el.extend(
                [
                    mk_run(
                        "Subject words  ",
                        "Times New Roman",
                        "Times New Roman",
                        14.0,
                        True,
                    ),
                    mk_run(sw_body, "Times New Roman", "Times New Roman", 12.0, False),
                ]
            )
            subj_words_p = el
        else:
            fmt_para(
                el,
                "Times New Roman" if in_en else "宋体",
                "Times New Roman",
                12.0,
                False,
                "both",
                360,
                True,
                sid=sid_norm,
            )

    for el in list(sec2_els):
        if el.tag == qn("w:p") and not p_text(el) and not has_draw(el):
            body.remove(el)
            sec2_els.remove(el)
    for idx, el in enumerate(list(sec2_els)):
        if el.tag != qn("w:p"):
            continue
        t = p_text(el)
        if re.match(r"^图\s*\d+\b", t) and len(t) <= 80:
            prv, nxt = el.getprevious(), el.getnext()
            if (prv is None or not has_draw(prv)) and nxt is not None and has_draw(nxt):
                el.addprevious(nxt)
        elif re.match(r"^表\s*\d+\b", t) and len(t) <= 80:
            prv, nxt = el.getprevious(), el.getnext()
            if (
                (nxt is None or nxt.tag != qn("w:tbl"))
                and prv is not None
                and prv.tag == qn("w:tbl")
            ):
                prv.addprevious(el)

    sec2_els = [el for el in body if el.tag in (qn("w:p"), qn("w:tbl"))]
    sec2_els = sec2_els[sec2_els.index(abbr_el) :]
    bm_id = (
        max(
            [
                int(b.get(qn("w:id"), "0"))
                for b in body.iter(qn("w:bookmarkStart"))
                if b.get(qn("w:id"), "").isdigit()
            ]
            + [100]
        )
        + 1
    )
    toc_specs = []
    in_refs, ref_idx = False, 0
    for el in sec2_els:
        if el.tag == qn("w:tbl"):
            fmt_data_table(el, sid_norm)
            continue
        t = p_text(el)
        if has_draw(el):
            fmt_para(el, jc="center", line=240, sid=sid_norm)
        elif t in L1_SET:
            in_refs = t == "参考文献"
            fmt_para(
                el,
                "黑体",
                "Times New Roman",
                14.0,
                False,
                "center",
                360,
                pbb=(t != "中英文缩略词表"),
                sid=sid_h1,
            )
            bm = f"_Toc{bm_id}"
            el.insert(1, w_el("bookmarkStart", id=bm_id, name=bm))
            el.append(w_el("bookmarkEnd", id=bm_id))
            toc_specs.append((1, t, bm))
            bm_id += 1
        elif t in L2_SET:
            fmt_para(
                el, "黑体", "Times New Roman", 12.0, False, "left", 360, sid=sid_h2
            )
            bm = f"_Toc{bm_id}"
            el.insert(1, w_el("bookmarkStart", id=bm_id, name=bm))
            el.append(w_el("bookmarkEnd", id=bm_id))
            toc_specs.append((2, t, bm))
            bm_id += 1
        elif t.endswith("（续）"):
            is_l2 = t[:-3].strip() in L2_SET
            fmt_para(
                el,
                "黑体",
                "Times New Roman",
                12.0 if is_l2 else 14.0,
                False,
                "left" if is_l2 else "center",
                360,
                sid=sid_norm,
            )
        elif re.match(r"^图\s*\d+\b", t) and len(t) <= 80:
            fmt_para(
                el, "宋体", "Times New Roman", 10.5, False, "center", 240, sid=sid_norm
            )
        elif re.match(r"^表\s*\d+\b", t) and len(t) <= 80:
            fmt_para(
                el, "宋体", "Times New Roman", 12.0, True, "center", 240, sid=sid_norm
            )
        elif in_refs:
            ref_idx += 1
            body_ref = re.sub(r"^[【［\[]\s*\d+\s*[】］\]]\s*", "", t)
            for ch in list(el):
                el.remove(ch)
            el.append(
                mk_run(
                    f"[{ref_idx}] {body_ref}", "宋体", "Times New Roman", 12.0, False
                )
            )
            fmt_para(
                el, "宋体", "Times New Roman", 12.0, False, "both", 360, sid=sid_norm
            )
        else:
            fmt_para(
                el,
                "宋体",
                "Times New Roman",
                12.0,
                False,
                "both",
                360,
                True,
                sid=sid_norm,
            )

    toc_head = w_el("p")
    toc_head.append(mk_run("目录", "黑体", "Times New Roman", 14.0, True))
    fmt_para(
        toc_head,
        "黑体",
        "Times New Roman",
        14.0,
        True,
        "center",
        360,
        pbb=True,
        sid=sid_norm,
    )
    abs_cn_el.addprevious(toc_head)
    toc_res_nodes = []
    last_toc_p = toc_head
    for idx, (lvl, title, bm) in enumerate(toc_specs):
        tp = w_el("p")
        tabs = w_el("tabs")
        tabs.append(w_el("tab", val="right", leader="dot", pos=8787))
        fmt_para(
            tp,
            "黑体",
            "黑体",
            14.0,
            False,
            line=360,
            sid=sid_t1 if lvl == 1 else sid_t2,
            left=0 if lvl == 1 else 420,
            tabs=tabs,
        )
        if idx == 0:
            it = w_el("instrText")
            it.set(XML_SPACE, "preserve")
            it.text = ' TOC \\o "1-3" \\h \\z \\u '
            tp.extend(
                [
                    mk_run(extra=w_el("fldChar", fldCharType="begin")),
                    mk_run(extra=it),
                    mk_run(extra=w_el("fldChar", fldCharType="separate")),
                ]
            )
        hl = w_el("hyperlink", anchor=bm, history=1)
        pi = w_el("instrText")
        pi.set(XML_SPACE, "preserve")
        pi.text = f" PAGEREF {bm} \\h "
        res_r = mk_run("1", "黑体", "黑体", 14.0, False)
        hl.extend(
            [
                mk_run(title, "黑体", "黑体", 14.0, False),
                mk_run(extra=w_el("tab")),
                mk_run(extra=w_el("fldChar", fldCharType="begin")),
                mk_run(extra=pi),
                mk_run(extra=w_el("fldChar", fldCharType="separate")),
                res_r,
                mk_run(extra=w_el("fldChar", fldCharType="end")),
            ]
        )
        tp.append(hl)
        if idx == len(toc_specs) - 1:
            tp.append(mk_run(extra=w_el("fldChar", fldCharType="end")))
        abs_cn_el.addprevious(tp)
        toc_res_nodes.append((lvl, nospace(title), res_r.find(qn("w:t"))))
        last_toc_p = tp

    doc.add_section(WD_SECTION.NEW_PAGE)
    doc.add_section(WD_SECTION.NEW_PAGE)
    doc.settings.odd_and_even_pages_header_footer = False
    s0, s1, s2 = doc.sections[0], doc.sections[1], doc.sections[2]
    for s, fmt_v in ((s0, None), (s1, "upperRoman"), (s2, "decimal")):
        s.top_margin, s.bottom_margin, s.left_margin, s.right_margin = (
            Cm(2.5),
            Cm(2.5),
            Cm(3.0),
            Cm(2.5),
        )
        s.different_first_page_header_footer = False
        s.header.is_linked_to_previous = False
        s.footer.is_linked_to_previous = False
        for hf in (s.header, s.footer):
            for p in list(hf._element.findall(qn("w:p")))[1:]:
                hf._element.remove(p)
            for ch in list(hf.paragraphs[0]._element):
                hf.paragraphs[0]._element.remove(ch)
            fmt_para(
                hf.paragraphs[0]._element,
                "Times New Roman",
                "Times New Roman",
                10.5,
                False,
                "center",
                240,
                sid=sid_norm,
            )
        sp = s._sectPr
        for tg in ("w:titlePg", "w:pgNumType", "w:type"):
            for x in list(sp.findall(qn(tg))):
                sp.remove(x)
        for ref_tg in ("w:headerReference", "w:footerReference"):
            for x in list(sp.findall(qn(ref_tg))):
                if x.get(qn("w:type")) != "default":
                    sp.remove(x)
        pg_sz = sp.find(qn("w:pgSz"))
        tp_el = w_el("type", val="nextPage")
        sp.insert(sp.index(pg_sz) if pg_sz is not None else 0, tp_el)
        if fmt_v:
            pg_mar = sp.find(qn("w:pgMar"))
            sp.insert(
                (sp.index(pg_mar) + 1) if pg_mar is not None else len(sp),
                w_el("pgNumType", fmt=fmt_v, start=1),
            )
            fp = s.footer.paragraphs[0]._element
            pi = w_el("instrText")
            pi.set(XML_SPACE, "preserve")
            pi.text = " PAGE "
            fp.extend(
                [
                    mk_run(
                        ea="宋体",
                        asc="Times New Roman",
                        pt=10.5,
                        extra=w_el("fldChar", fldCharType="begin"),
                    ),
                    mk_run(ea="宋体", asc="Times New Roman", pt=10.5, extra=pi),
                    mk_run(
                        ea="宋体",
                        asc="Times New Roman",
                        pt=10.5,
                        extra=w_el("fldChar", fldCharType="separate"),
                    ),
                    mk_run("1", "宋体", "Times New Roman", 10.5, False),
                    mk_run(
                        ea="宋体",
                        asc="Times New Roman",
                        pt=10.5,
                        extra=w_el("fldChar", fldCharType="end"),
                    ),
                ]
            )

    sp0, sp1 = s0._sectPr, s1._sectPr
    dp0, dp1 = sp0.getparent().getparent(), sp1.getparent().getparent()
    last_toc_p.find(qn("w:pPr")).append(sp0)
    subj_words_p.find(qn("w:pPr")).append(sp1)
    body.remove(dp0)
    body.remove(dp1)

    for part in doc.part.package.parts:
        if re.search(r"/header\d*\.xml$", str(part.partname)) and hasattr(
            part, "element"
        ):
            for t in part.element.iter(qn("w:t")):
                t.text = ""
            for bdr in list(part.element.iter(qn("w:pBdr"))):
                bdr.getparent().remove(bdr)

    # Allow enough room for both titles and all six student and supervisor fields.
    for block in body:
        is_table = block.tag == qn("w:tbl")
        paragraphs = [block] if block.tag == qn("w:p") else list(block.iter(qn("w:p")))
        for para in paragraphs:
            ppr = para.get_or_add_pPr()
            spacing = ppr.find(qn("w:spacing"))
            if spacing is None:
                spacing = w_el("spacing")
                ppr.append(spacing)
            spacing.set(qn("w:line"), "240")
            spacing.set(qn("w:lineRule"), "auto")
            spacing.set(qn("w:before"), "0")
            spacing.set(qn("w:after"), "0")
        if is_table:
            break
    doc.save(out_path)
    with tempfile.TemporaryDirectory() as td:
        prof = Path(td, "lo").as_uri()
        subprocess.run(
            [
                "soffice",
                "--headless",
                f"-env:UserInstallation={prof}",
                "--convert-to",
                "pdf",
                "--outdir",
                td,
                out_path,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        pdf_path = os.path.join(td, os.path.splitext(src_name)[0] + ".pdf")
        raw = subprocess.run(
            ["pdftotext", pdf_path, "-"], check=True, capture_output=True, text=True
        ).stdout
        raw_pages = raw.split("\f")
        if raw_pages and not nospace(raw_pages[-1]):
            raw_pages.pop()
        pg_ns = [nospace(pg) for pg in raw_pages]
        pg_lines = [
            {nospace(ln) for ln in pg.splitlines() if nospace(ln)} for pg in raw_pages
        ]
        p_sw = next((i for i, pg in enumerate(pg_ns) if "Subjectwords" in pg), 4)
        p_ab = next(
            (
                i
                for i in range(p_sw + 1, len(pg_ns))
                if "中英文缩略词表" in pg_lines[i] or "中英文缩略词表" in pg_ns[i]
            ),
            p_sw + 1,
        )
        cur = p_ab
        for idx, (lvl, t_ns, res_t) in enumerate(toc_res_nodes):
            lo = cur + (1 if lvl == 1 and idx > 0 else 0)
            hit = next(
                (i for i in range(lo, len(pg_lines)) if t_ns in pg_lines[i]),
                next(
                    (i for i in range(lo, len(pg_ns)) if t_ns in pg_ns[i]), max(lo, cur)
                ),
            )
            cur = hit
            res_t.text = str(hit - p_ab + 1)
    doc.save(out_path)


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
