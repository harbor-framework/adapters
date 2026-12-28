#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for OfficeVal Task 021.

Template ambiguities documented:
1. Title wording: The template uses '毕业设计(论文)开题报告', '四．工作进度安排', and
   '五．主要参考文献', whereas the source ('毕业设计论文.docx') uses '毕业设计开题报告',
   '关键参数与实施计划', and '主要参考资料'. We preserve the source's exact cover title
   and Ch. 4/5 wording while adopting the template's manual '一．…五．' numbering style
   and keeping the 3 inner section headers ('毕业设计（论文）开题报告').
2. Cover info fields: The template cover lists '院校/专业/学号/姓名/指导教师/教师职称' with
   uneven leading spaces and sample values ('机械设计制造及其自动化', '讲师'), whereas the
   source table provides '题目/二级学院/专业/学号/学生姓名/指导教师'. We render all 6 source
   fields in the template's 16pt bold-label + 16pt underlined-fill style with uniform left
   alignment, 1.35x line spacing, and 4pt space-before.
3. Opinion signing table: The template's 3-row opinion table contains sample review comments
   on intangible cultural heritage, whereas the source's opinion lines are unsigned. We keep
   the template's 3-row signing frame ('指导教师意见/教研室审查意见/所在二级学院审查意见',
   signature lines, and '年 月 日' dates) with blank comment areas.
4. Filename phrasing: The prompt mentions '要改的版本（2）' and '第一个文件'; both refer to
   the non-template input '毕业设计论文.docx', from which both technology roadmap diagrams
   and their lead-in texts ('技术路线图', '研究技术路线如下') are removed.
"""

from copy import deepcopy
import io
import os
import re
import sys
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu

FLOW_NODES = ("现状调研剖析", "明确优化设计目标", "形成完整设计方案")


def sub_el(parent, tag, **attrs):
    el = OxmlElement(tag)
    for k, v in attrs.items():
        el.set(qn(k) if ":" in k else k, str(v))
    parent.append(el)
    return el


def fmt_run(
    run, east="宋体", ascii_f="Times New Roman", sz=24, bold=False, underline=False
):
    rPr = run._r.get_or_add_rPr()
    for t in (
        "w:rStyle",
        "w:rFonts",
        "w:b",
        "w:bCs",
        "w:sz",
        "w:szCs",
        "w:u",
        "w:color",
    ):
        for old in rPr.findall(qn(t)):
            rPr.remove(old)
    sub_el(
        rPr,
        "w:rFonts",
        **{"w:ascii": ascii_f, "w:hAnsi": ascii_f, "w:eastAsia": east, "w:cs": ascii_f},
    )
    sub_el(rPr, "w:b", **({"w:val": "0"} if not bold else {}))
    sub_el(rPr, "w:bCs", **{"w:val": "1" if bold else "0"})
    sub_el(rPr, "w:sz", **{"w:val": sz})
    sub_el(rPr, "w:szCs", **{"w:val": sz})
    if underline:
        sub_el(rPr, "w:u", **{"w:val": "single"})


def fmt_para(
    p,
    jc="left",
    fl=0,
    flc=0,
    left=0,
    right=0,
    line=440,
    rule="exact",
    before=0,
    after=0,
    pb=False,
    kn=False,
    mark_sz=24,
):
    pPr = p._p.get_or_add_pPr()
    for t in (
        "w:pStyle",
        "w:numPr",
        "w:sectPr",
        "w:pageBreakBefore",
        "w:keepNext",
        "w:jc",
        "w:ind",
        "w:spacing",
        "w:rPr",
        "w:tabs",
    ):
        for old in pPr.findall(qn(t)):
            pPr.remove(old)
    if pb:
        sub_el(pPr, "w:pageBreakBefore")
    if kn:
        sub_el(pPr, "w:keepNext")
    sub_el(
        pPr,
        "w:spacing",
        **{"w:before": before, "w:after": after, "w:line": line, "w:lineRule": rule},
    )
    sub_el(
        pPr,
        "w:ind",
        **{
            "w:left": left,
            "w:right": right,
            "w:firstLine": fl,
            "w:firstLineChars": flc,
        },
    )
    sub_el(pPr, "w:jc", **{"w:val": jc})
    rPr = sub_el(pPr, "w:rPr")
    sub_el(
        rPr,
        "w:rFonts",
        **{
            "w:ascii": "Times New Roman",
            "w:hAnsi": "Times New Roman",
            "w:eastAsia": "宋体",
        },
    )
    sub_el(rPr, "w:sz", **{"w:val": mark_sz})
    sub_el(rPr, "w:szCs", **{"w:val": mark_sz})


def new_p(doc, text="", east="宋体", sz=24, bold=False, **p_kw):
    p = doc.add_paragraph()
    fmt_para(p, mark_sz=sz, **p_kw)
    if text:
        r = p.add_run(text)
        fmt_run(r, east=east, sz=sz, bold=bold)
    return p._p


def pad_fill(val, width=30):
    units = sum(2 if ord(c) > 127 else 1 for c in val)
    rem = max(2, width - units)
    l_pad, r_pad = rem // 2, rem - rem // 2
    side = lambda n: "\u3000" * (n // 2) + (" " if n % 2 else "")
    r_str = side(r_pad)
    return side(l_pad) + val + (r_str[:-1] + "\u00a0" if r_str else "\u00a0")


def setup_table(tbl, col_widths):
    tbl._tbl.remove(tbl._tbl.find(qn("w:tblGrid"))) if tbl._tbl.find(
        qn("w:tblGrid")
    ) is not None else None
    for tr in list(tbl._tbl.findall(qn("w:tr"))):
        tbl._tbl.remove(tr)
    tblPr = tbl._tbl.find(qn("w:tblPr"))
    for t in ("w:tblpPr", "w:jc", "w:tblW", "w:tblBorders"):
        for old in tblPr.findall(qn(t)):
            tblPr.remove(old)
    sub_el(tblPr, "w:tblW", **{"w:w": sum(col_widths), "w:type": "dxa"})
    sub_el(tblPr, "w:jc", **{"w:val": "center"})
    bds = sub_el(tblPr, "w:tblBorders")
    for side, val, sz in (
        ("top", "double", 6),
        ("bottom", "double", 6),
        ("left", "single", 6),
        ("right", "single", 6),
        ("insideH", "single", 4),
        ("insideV", "single", 4),
    ):
        sub_el(
            bds,
            f"w:{side}",
            **{"w:val": val, "w:sz": sz, "w:space": 0, "w:color": "auto"},
        )
    grid = OxmlElement("w:tblGrid")
    for w in col_widths:
        sub_el(grid, "w:gridCol", **{"w:w": w})
    tblPr.addnext(grid)


def add_tr(tbl, widths, span=1, min_h=None, cant_split=False, valign=None):
    tr = sub_el(tbl._tbl, "w:tr")
    if min_h or cant_split:
        trPr = sub_el(tr, "w:trPr")
        if cant_split:
            sub_el(trPr, "w:cantSplit")
        if min_h:
            sub_el(trPr, "w:trHeight", **{"w:val": min_h, "w:hRule": "atLeast"})
    tcs = []
    for w in widths:
        tc = sub_el(tr, "w:tc")
        tcPr = sub_el(tc, "w:tcPr")
        sub_el(tcPr, "w:tcW", **{"w:w": w, "w:type": "dxa"})
        if span > 1:
            sub_el(tcPr, "w:gridSpan", **{"w:val": span})
        if valign:
            sub_el(tcPr, "w:vAlign", **{"w:val": valign})
        tcs.append(tc)
    return tcs


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    files = sorted(
        f
        for f in os.listdir(in_dir)
        if f.lower().endswith(".docx") and not f.startswith("~")
    )
    tpl_f = next(f for f in files if "模版" in f or "模板" in f)
    src_f = next(f for f in files if f != tpl_f)
    src = Document(os.path.join(in_dir, src_f))
    doc = Document(os.path.join(in_dir, tpl_f))

    # 1. Extract cover info, Fig 1 image, schedule rows, and body sections from source
    icells, seen = [], set()
    for r in src.tables[0].rows:
        for c in r.cells:
            if c._tc not in seen:
                seen.add(c._tc)
                icells.append(c.text.strip())
    kv = {
        re.sub(r"\s+", "", icells[i]): icells[i + 1]
        for i in range(0, len(icells) - 1, 2)
    }
    pick = lambda ks: next((v for k, v in kv.items() if any(x in k for x in ks)), "")
    cover_kv = [
        ("题　　目：", pick(("题目", "课题"))),
        ("二级学院：", pick(("二级学院", "学院"))),
        ("专　　业：", pick(("专业",))),
        ("学　　号：", pick(("学号",))),
        ("学生姓名：", pick(("姓名",))),
        ("指导教师：", pick(("指导教师",))),
    ]

    fig1 = None
    for p in src.paragraphs:
        for tag in ("wp:inline", "wp:anchor"):
            for el in p._p.iter(qn(tag)):
                ext, blip = el.find(qn("wp:extent")), next(el.iter(qn("a:blip")), None)
                if ext is not None and blip is not None:
                    cx, cy = int(ext.get("cx") or 0), int(ext.get("cy") or 0)
                    rid = blip.get(qn("r:embed"))
                    if (
                        cy > 0
                        and 0.70 <= cx / cy <= 1.45
                        and rid in src.part.related_parts
                    ):
                        sr = next(el.iter(qn("a:srcRect")), None)
                        fig1 = (
                            src.part.related_parts[rid].blob,
                            cx,
                            cy,
                            deepcopy(sr) if sr is not None else None,
                        )

    sched_tbl = next(
        t
        for t in src.tables
        if "阶段" in "".join(c.text for r in t.rows for c in r.cells)
    )
    sched_rows = []
    for r in sched_tbl.rows:
        seen_r, vals = set(), []
        for c in r.cells:
            if id(c._tc) not in seen_r:
                seen_r.add(id(c._tc))
                vals.append(re.sub(r"[\t\r\n]+", " ", c.text).strip())
        if len(vals) == 3 and any(vals):
            sched_rows.append(vals)

    buckets = {"m1": [], "m2": [], "ref": []}
    cur = None
    for p in src.paragraphs:
        raw = p.text.strip()
        sq = re.sub(r"\s+", "", raw)
        if not sq or any(w in sq for w in FLOW_NODES):
            continue
        if len(sq) <= 20 and ("技术路线图" in sq or "研究技术路线如下" in sq):
            continue
        if any(
            sq.startswith(x) for x in ("指导教师意见", "专业负责人意见", "学院审核意见")
        ):
            break
        cleaned = re.sub(
            r"[，,。；;]?\s*[^，,。；;]*(?:技术路线图|研究技术路线如下)[^。！？]*[。！？：:\s]*",
            "。",
            raw,
        )
        cleaned = re.sub(r"。{2,}", "。", cleaned).lstrip("。").strip()
        sq = re.sub(r"\s+", "", cleaned)
        if not sq:
            continue
        stem = re.sub(r"^[一二三四五][．.、,，\s]*", "", cleaned)
        if "研究目的及意义" in sq and len(sq) <= 14:
            cur = "m1"
            buckets[cur].append(("ch", "一．" + stem))
        elif "行业研究现状" in sq and len(sq) <= 14:
            buckets["m1"].append(("ch", "二．" + stem))
        elif "播撒机构示意结构" in sq:
            buckets["m1"].append(("fig1", cleaned))
        elif "研究内容与技术方案" in sq and len(sq) <= 16:
            cur = "m2"
            buckets[cur].append(("ch", "三．" + stem))
        elif "关键参数与实施计划" in sq and len(sq) <= 16:
            buckets["m2"].append(("ch", "四．" + stem))
        elif "主要参考资料" in sq and len(sq) <= 14:
            cur = "ref"
            buckets[cur].append(("ch", "五．" + stem))
        elif cur == "ref" and re.match(r"^\[\s*[1-4]\s*\]", sq):
            buckets["ref"].append(("ref", cleaned))
        elif cur in ("m1", "m2"):
            kind = (
                "sub"
                if re.match(r"^(?:[（(][一二三四五][)）]|3\.[12])", sq)
                else "prose"
            )
            buckets[cur].append((kind, cleaned))

    # 2. Preserve badge & instruction page from template; configure A4 + margins
    body_ps = list(doc.paragraphs)
    badge_p = next(
        p for p in body_ps if next(p._p.iter(qn("wp:extent")), None) is not None
    )
    pPr_b = badge_p._p.get_or_add_pPr()
    for old in pPr_b.findall(qn("w:jc")):
        pPr_b.remove(old)
    sub_el(pPr_b, "w:jc", **{"w:val": "center"})

    req_idx = next(
        i
        for i, p in enumerate(body_ps)
        if re.sub(r"\s+", "", p.text) == "开题报告填写要求"
    )
    req_els = []
    for p in body_ps[req_idx:]:
        sq = re.sub(r"\s+", "", p.text)
        if re.match(r"^毕业设计[（(]?论?文?[)）]?开题报告$", sq):
            break
        if sq or len(req_els) == 1:
            for old in p._p.get_or_add_pPr().findall(qn("w:sectPr")):
                p._p.pPr.remove(old)
            req_els.append(p._p)
    sub_el(req_els[0].get_or_add_pPr(), "w:pageBreakBefore")

    sect = doc.element.body.find(qn("w:sectPr"))
    for t in ("w:pgSz", "w:pgMar"):
        for old in sect.findall(qn(t)):
            sect.remove(old)
    sub_el(sect, "w:pgSz", **{"w:w": 11906, "w:h": 16838, "w:orient": "portrait"})
    sub_el(
        sect,
        "w:pgMar",
        **{
            "w:top": 1247,
            "w:bottom": 1134,
            "w:left": 1417,
            "w:right": 1304,
            "w:header": 851,
            "w:footer": 992,
            "w:gutter": 0,
        },
    )

    # 3. Populate the 4 framed tables
    W, cols = 9184, [2020, 4224, 2940]
    t_m1, t_m2, t_ref, t_opi = doc.tables[:4]

    def fill_items(tc, items):
        for kind, txt in items:
            if kind == "ch":
                tc.append(new_p(doc, txt, bold=True))
            elif kind == "sub":
                tc.append(new_p(doc, txt, bold=True))
            elif kind == "prose":
                tc.append(new_p(doc, txt, jc="both", fl=480, flc=200))
            elif kind == "ref":
                tc.append(new_p(doc, txt, jc="left", fl=0, flc=0))
            elif kind == "fig1":
                if fig1:
                    blob, cx, cy, sr = fig1
                    p_im = doc.add_paragraph()
                    fmt_para(
                        p_im,
                        jc="center",
                        line=240,
                        rule="auto",
                        before=60,
                        after=60,
                        kn=True,
                    )
                    r_im = p_im.add_run()
                    r_im.add_picture(io.BytesIO(blob), width=Emu(cx), height=Emu(cy))
                    if sr is not None:
                        bf = next(r_im._r.iter(qn("pic:blipFill")), None)
                        bl = (
                            next(bf.iter(qn("a:blip")), None)
                            if bf is not None
                            else None
                        )
                        if bl is not None:
                            bl.addnext(sr)
                    tc.append(p_im._p)
                tc.append(new_p(doc, txt, east="黑体", sz=21, jc="center"))

    setup_table(t_m1, [W])
    fill_items(add_tr(t_m1, [W])[0], buckets["m1"])

    setup_table(t_m2, cols)
    fill_items(add_tr(t_m2, [W], span=3)[0], buckets["m2"])
    for r_i, srow in enumerate(sched_rows):
        tcs = add_tr(t_m2, cols, min_h=460, cant_split=True, valign="center")
        for tc, val in zip(tcs, srow):
            tc.append(
                new_p(
                    doc,
                    val,
                    jc="center",
                    bold=(r_i == 0),
                    kn=(r_i < len(sched_rows) - 1),
                )
            )

    setup_table(t_ref, [W])
    fill_items(add_tr(t_ref, [W])[0], buckets["ref"])

    setup_table(t_opi, [W])
    opi_specs = (
        ("指导教师意见：", "指导教师：________________"),
        ("教研室审查意见：", "专业负责人：________________"),
        ("所在二级学院审查意见：", "二级学院负责人：________________"),
    )
    for o_title, o_sign in opi_specs:
        tc = add_tr(t_opi, [W], min_h=2900, cant_split=True)[0]
        tc.append(new_p(doc, o_title, bold=True))
        tc.append(new_p(doc, ""))
        tc.append(new_p(doc, ""))
        tc.append(new_p(doc, o_sign, jc="right", right=480))
        tc.append(new_p(doc, "年    月    日", jc="right", right=480))

    # 4. Assemble cover, instructions, 3 report name headers, and 4 tables in body order
    cover_els = [
        badge_p._p,
        new_p(
            doc,
            "澜州应用技术学院",
            east="楷体_GB2312",
            sz=52,
            jc="center",
            line=360,
            rule="auto",
            before=120,
            after=60,
        ),
        new_p(
            doc,
            "毕业设计开题报告",
            east="黑体",
            sz=72,
            jc="center",
            line=360,
            rule="auto",
            before=60,
            after=240,
        ),
        new_p(doc, "", sz=24, line=360, rule="auto"),
    ]
    for lab, val in cover_kv:
        p = doc.add_paragraph()
        fmt_para(
            p,
            jc="left",
            left=1390,
            line=324,
            rule="auto",
            before=80,
            after=0,
            mark_sz=32,
        )
        r1 = p.add_run(lab)
        fmt_run(r1, sz=32, bold=True)
        r2 = p.add_run(pad_fill(val))
        fmt_run(r2, sz=32, bold=False, underline=True)
        cover_els.append(p._p)
    for _ in range(4):
        cover_els.append(new_p(doc, "", sz=24, line=360, rule="auto"))
    cover_els.append(
        new_p(
            doc, "年    月    日", sz=24, jc="center", line=300, rule="auto", before=120
        )
    )

    name_row = lambda: new_p(
        doc,
        "毕业设计（论文）开题报告",
        sz=36,
        bold=True,
        jc="center",
        line=360,
        rule="auto",
        after=120,
        pb=True,
        kn=True,
    )
    seq = [
        *cover_els,
        *req_els,
        name_row(),
        t_m1._tbl,
        name_row(),
        t_m2._tbl,
        new_p(doc, "", sz=10, line=100, rule="exact"),
        t_ref._tbl,
        name_row(),
        t_opi._tbl,
        new_p(doc, "", sz=12, line=120, rule="exact"),
    ]
    body = doc.element.body
    for ch in list(body):
        if ch is not sect:
            body.remove(ch)
    for el in seq:
        sect.addprevious(el)

    doc.save(os.path.join(out_dir, src_f))


if __name__ == "__main__":
    main()
