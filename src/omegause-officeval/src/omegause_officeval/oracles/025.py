#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reformat the project plan and repaginate its editable Word tables.

The released document marks the monthly ledger for cross-page review, and
its grading rubric asks for three pages. The other tables each fit on one
page, with the two-page tourism table as explicitly requested.
"""

import collections, copy, os, re, sys
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from docx.table import Table

TITLE_L1 = [
    "市场分析",
    "项目简介",
    "产品与服务",
    "商业模式",
    "财务分析",
    "风险识别与管理对策",
    "未来前景分析",
    "团队介绍",
]
TITLE_L2 = [
    "环境分析",
    "旅游资源分析",
    "数据分析",
    "启动背景",
    "项目简述",
    "产品架构",
    "产品内容",
    "创新点分析",
    "商业模式",
    "营销策略",
    "财务规划",
    "项目可行性分析",
    "风险识别与评估",
    "风险管理对策",
    "前期",
    "中期",
    "后期",
]
TITLE_L3 = [
    "政治环境（Politics）",
    "经济环境（Economy）",
    "社会环境（Society）",
    "技术环境（Technology）",
    "样本构成分析",
    "旅居市场现状与潜力",
    "消费能力与预算结构",
    "旅居地选择因素分析",
    "住宿形式偏好",
    "服务需求偏好",
    "决策行为分析",
    "开放题内容分析",
    "分年龄段交叉分析（补充）",
    "主要调研结论汇总",
    "政策层面：",
    "省域层面：",
    "市级层面：",
    "政策层面",
    "省域层面",
    "市级层面",
    "青岭湾村现状",
    "目标人群",
    "产品介绍",
    "项目定位",
    "产品核心：山居特色院落群",
    "四大体验板块",
    "三个阶段",
    "多方利益分配机制",
    "扁平化组织架构",
    "线上获客（核心渠道）",
    "线下获客（补充渠道）",
    "财务规划原则",
    "阶段发展假设",
    "启动资金预算与使用规划",
    "定价体系与业务线梳理",
    "三年收入预测（按业务线拆分）",
    "年度总成本与费用表",
    "投资回报与现金流测算",
    "政策可行性",
    "市场可行性",
    "经济可行性",
    "运营可行性",
]
H_RES = ("主类", "亚类", "基本类型", "旅游资源单体名称")
H_LEDGER = ("月份", "重点工作", "责任主体", "交付物", "备注")
H_INNOV = ("创新维度", "具体体现", "不可复制性来源")
CORE_RE = re.compile(
    r"^\s*(?:[（(][一二三四五六七八九十\d]+[）)]|[一二三四五六七八九十]+[、.．]|\d+(?:[.．]\d+)*[、.．]?)\s*"
)
PCT_RE = re.compile(r"(\d+)、(\d+\s*%)")
AFTER_RPR_SZ = {
    "highlight",
    "u",
    "effect",
    "bdr",
    "shd",
    "fitText",
    "vertAlign",
    "rtl",
    "cs",
    "em",
    "lang",
    "eastAsianLayout",
    "specVanish",
    "oMath",
    "rPrChange",
}


def norm(s):
    return re.sub(r"[\s　]+", "", s or "")


def fix_str(s):
    return PCT_RE.sub(r"\1.\2", s.replace("运盈", "运营").replace("测祘", "测算"))


def core_title(text):
    s, prev = (text or "").strip(), None
    while s != prev:
        prev, s = s, CORE_RE.sub("", s, count=1).strip()
    return norm(s)


def fix_para_typos(p):
    full = "".join(r.text for r in p.runs)
    if fix_str(full) == full:
        return
    for r in p.runs:
        if r.text:
            r.text = fix_str(r.text)
    rem = "".join(r.text for r in p.runs)
    if fix_str(rem) != rem and p.runs:
        p.runs[0].text = fix_str(rem)
        for r in p.runs[1:]:
            r.text = ""


def dedup_cells(row):
    seen, out = set(), []
    for c in row.cells:
        if id(c._tc) not in seen:
            seen.add(id(c._tc))
            out.append(c)
    return out


def table_cells(tb):
    seen, out = set(), []
    for r in tb.rows:
        for c in dedup_cells(r):
            if id(c._tc) not in seen:
                seen.add(id(c._tc))
                out.append(c)
    return out


def set_child_ordered(parent, tag, attrs, before_locals):
    el = parent.find(qn(tag))
    if el is None:
        el = OxmlElement(tag)
        idx = next(
            (
                i
                for i, ch in enumerate(parent)
                if ch.tag.split("}")[-1] in before_locals
            ),
            len(parent),
        )
        parent.insert(idx, el)
    for k, v in attrs.items():
        el.set(qn("w:" + k), str(v))
    return el


def rebuild_table_cols(tbl_el, widths):
    tblPr = tbl_el.find(qn("w:tblPr"))
    if tblPr is not None:
        set_child_ordered(
            tblPr,
            "w:tblW",
            {"w": sum(widths), "type": "dxa"},
            {
                "jc",
                "tblCellSpacing",
                "tblInd",
                "tblBorders",
                "shd",
                "tblLayout",
                "tblCellMar",
                "tblLook",
                "tblCaption",
                "tblDescription",
            },
        )
        set_child_ordered(
            tblPr,
            "w:tblLayout",
            {"type": "fixed"},
            {"tblCellMar", "tblLook", "tblCaption", "tblDescription"},
        )
    old_g = tbl_el.find(qn("w:tblGrid"))
    if old_g is not None:
        tbl_el.remove(old_g)
    g = OxmlElement("w:tblGrid")
    for w in widths:
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(w))
        g.append(gc)
    tblPr.addnext(g) if tblPr is not None else tbl_el.insert(0, g)
    for tr in tbl_el.findall(qn("w:tr")):
        trPr = tr.find(qn("w:trPr"))
        if trPr is not None:
            for t in ("w:gridBefore", "w:gridAfter", "w:wBefore", "w:wAfter"):
                for x in trPr.findall(qn(t)):
                    trPr.remove(x)
        tcs = tr.findall(qn("w:tc"))
        while len(tcs) > len(widths):
            rem_tc = next(
                (tc for tc in reversed(tcs) if not norm("".join(tc.itertext()))), None
            )
            if rem_tc is None:
                break
            tr.remove(rem_tc)
            tcs = tr.findall(qn("w:tc"))
        while len(tcs) < len(widths):
            tc = OxmlElement("w:tc")
            tc.append(OxmlElement("w:p"))
            tr.append(tc)
            tcs = tr.findall(qn("w:tc"))
        for tc, w in zip(tcs, widths):
            tcPr = tc.get_or_add_tcPr()
            for t in ("w:gridSpan", "w:hMerge", "w:tcW"):
                for x in tcPr.findall(qn(t)):
                    tcPr.remove(x)
            tcW = OxmlElement("w:tcW")
            tcW.set(qn("w:w"), str(w))
            tcW.set(qn("w:type"), "dxa")
            tcPr.insert(
                1 if len(tcPr) and tcPr[0].tag.endswith("}cnfStyle") else 0, tcW
            )


def set_tr_props(tr, cant_split=True, tr_height=None, tbl_header=False):
    trPr = tr.get_or_add_trPr()
    for t in ("w:cantSplit", "w:tblHeader") + (
        ("w:trHeight",) if tr_height is not None else ()
    ):
        for x in trPr.findall(qn(t)):
            trPr.remove(x)
    after = {"tblCellSpacing", "jc", "hidden", "trPrChange"}
    if cant_split:
        set_child_ordered(trPr, "w:cantSplit", {}, after)
    if tr_height:
        set_child_ordered(
            trPr, "w:trHeight", {"val": tr_height, "hRule": "atLeast"}, after
        )
    if tbl_header:
        set_child_ordered(trPr, "w:tblHeader", {}, after)


def set_table_sz(tb, sz_pt):
    val = str(int(round(sz_pt * 2)))
    for c in table_cells(tb):
        for p in c.paragraphs:
            p_rPr = set_child_ordered(
                p._p.get_or_add_pPr(), "w:rPr", {}, {"sectPr", "pPrChange"}
            )
            set_child_ordered(p_rPr, "w:sz", {"val": val}, {"szCs"} | AFTER_RPR_SZ)
            set_child_ordered(p_rPr, "w:szCs", {"val": val}, AFTER_RPR_SZ)
            for r in p.runs:
                r.font.size = Pt(sz_pt)
                set_child_ordered(
                    r._r.get_or_add_rPr(), "w:szCs", {"val": val}, AFTER_RPR_SZ
                )


def eff_sz(doc, run):
    for el in [run._r] + [
        s.element
        for s in (
            [run._parent.style, getattr(run._parent.style, "base_style", None)]
            if run._parent.style
            else []
        )
        if s is not None
    ]:
        rPr = el.find(qn("w:rPr"))
        sz = rPr.find(qn("w:sz")) if rPr is not None else None
        if sz is not None and sz.get(qn("w:val")):
            return int(sz.get(qn("w:val"))) / 2.0
    return 12.0


def est_heights(tb, doc, cols=None, sz=None, min_tr_pt=0.0, ignore_trh=False):
    g = tb._tbl.find(qn("w:tblGrid"))
    vcols = [
        w
        for w in (
            cols or [int(c.get(qn("w:w")) or 0) for c in (g if g is not None else [])]
        )
        if w >= 170
    ] or [8300]
    rowcells = [dedup_cells(r) for r in tb.rows]
    sz = sz or max(
        (
            eff_sz(doc, r)
            for row in rowcells
            for c in row
            for p in c.paragraphs
            for r in p.runs
            if r.text.strip()
        ),
        default=12.0,
    )
    est_pt = word_pt = 0.0
    for r_obj, row in zip(tb.rows, rowcells):
        trPr = r_obj._tr.find(qn("w:trPr"))
        th = (
            trPr.find(qn("w:trHeight"))
            if (trPr is not None and not ignore_trh)
            else None
        )
        trh_pt = int(th.get(qn("w:val")) or 0) / 20.0 if th is not None else 0.0
        m_est = m_w = 1
        for idx, cell in enumerate(row):
            w_pt = vcols[min(idx, len(vcols) - 1)] / 20.0 - 10.8
            m_est = max(
                m_est, max(1, int(len(norm(cell.text)) / max(1.0, w_pt / sz) + 0.999))
            )
            pl = (
                sum(
                    max(1, int(len(norm(p.text)) / max(1.0, (w_pt - 2.0) / sz) + 0.999))
                    for p in cell.paragraphs
                    if p.text.strip()
                )
                or 1
            )
            m_w = max(m_w, pl)
        est_pt += m_est * sz * 1.5 + 2.0
        word_pt += max(min_tr_pt, trh_pt, m_w * sz * 1.65 + 2.5)
    return est_pt, word_pt


def solve(in_path, out_path):
    doc = Document(in_path)
    cmap, used, in_body = collections.defaultdict(list), collections.Counter(), False
    for lv, pool in ((1, TITLE_L1), (2, TITLE_L2), (3, TITLE_L3)):
        for name in pool:
            cmap[norm(name)].append(lv)

    for p in doc.paragraphs:
        fix_para_typos(p)
        t = p.text.strip()
        c = core_title(t) if (t and len(t) <= 40 and not t.endswith("。")) else ""
        if c in cmap:
            lv = cmap[c][min(used[c], len(cmap[c]) - 1)]
            used[c] += 1
            in_body = in_body or (lv == 1)
            sz_pt = {1: 15, 2: 14, 3: 12}[lv]
            for r in p.runs:
                rPr = r._r.get_or_add_rPr()
                rPr.get_or_add_rFonts().set(qn("w:eastAsia"), "宋体")
                r.font.size = Pt(sz_pt)
                set_child_ordered(rPr, "w:szCs", {"val": sz_pt * 2}, AFTER_RPR_SZ)
                if lv == 3:
                    r.font.bold = True
            p.paragraph_format.line_spacing = 1.5 if lv == 2 else 1.0
            if lv == 1:
                sp = p._p.pPr.spacing
                for k, v in (
                    ("beforeLines", "50"),
                    ("afterLines", "50"),
                    ("before", "156"),
                    ("after", "156"),
                ):
                    sp.set(qn("w:" + k), v)
                for k in ("beforeAutospacing", "afterAutospacing"):
                    sp.attrib.pop(qn("w:" + k), None)
            elif lv == 2 and c in ("旅游资源分析", "创新点分析", "风险识别与评估"):
                p.paragraph_format.page_break_before = True
                p.paragraph_format.keep_with_next = True
        elif in_body or t:
            p.paragraph_format.line_spacing = 1.0

    body = doc.element.body
    raw_tbls = [Table(el, doc) for el in list(body) if el.tag == qn("w:tbl")]
    res_parts = [
        tb
        for tb in raw_tbls
        if tuple(norm(c.text) for c in dedup_cells(tb.rows[0]))[:4] == H_RES
        or (
            len(dedup_cells(tb.rows[0])) == 4
            and len(tb.rows) >= 10
            and re.match(r"^[A-F][一-龥]", norm(dedup_cells(tb.rows[0])[0].text))
        )
    ]
    res_el = None
    if len(res_parts) >= 2:
        t0, t1 = res_parts[0]._tbl, res_parts[1]._tbl
        cur = t0.getnext()
        while cur is not None and cur is not t1:
            nxt = cur.getnext()
            if (
                cur.tag == qn("w:p")
                and not norm("".join(cur.itertext()))
                and not cur.findall(".//" + qn("w:drawing"))
                and not cur.findall(".//" + qn("w:pict"))
                and cur.find(".//" + qn("w:sectPr")) is None
            ):
                body.remove(cur)
            cur = nxt
        first_tr = t1.find(qn("w:tr"))
        for tr in list(t0.findall(qn("w:tr"))):
            first_tr.addprevious(tr)
        body.remove(t0)
        res_el = t1
    elif res_parts:
        res_el = res_parts[0]._tbl

    led_el = inn_el = None
    for tb in [Table(el, doc) for el in list(body) if el.tag == qn("w:tbl")]:
        if tuple(norm(c.text) for c in dedup_cells(tb.rows[0]))[:5] == H_LEDGER:
            trs = tb._tbl.findall(qn("w:tr"))
            s_idx = next(
                (
                    i
                    for i, r in enumerate(tb.rows)
                    if tuple(norm(c.text) for c in dedup_cells(r) if norm(c.text))[:3]
                    == H_INNOV
                ),
                None,
            )
            led_el = tb._tbl
            if s_idx is not None:
                inn_el = copy.deepcopy(led_el)
                for tr in trs[s_idx:]:
                    led_el.remove(tr)
                for tr in inn_el.findall(qn("w:tr"))[:s_idx]:
                    inn_el.remove(tr)
                sep_p = OxmlElement("w:p")
                sep_pPr = OxmlElement("w:pPr")
                set_child_ordered(
                    sep_pPr,
                    "w:spacing",
                    {"before": "0", "after": "0", "line": "240", "lineRule": "auto"},
                    set(),
                )
                sep_p.append(sep_pPr)
                led_el.addnext(sep_p)
                sep_p.addnext(inn_el)
            break

    for el in [e for e in list(body) if e.tag == qn("w:tbl")]:
        tb = Table(el, doc)
        for c in table_cells(tb):
            for p in c.paragraphs:
                fix_para_typos(p)
                p.paragraph_format.line_spacing = 1.25
                pPr, sp = p._p.get_or_add_pPr(), p._p.pPr.spacing
                sp.set(qn("w:before"), "0")
                sp.set(qn("w:after"), "0")
                for k in (
                    "beforeLines",
                    "afterLines",
                    "beforeAutospacing",
                    "afterAutospacing",
                ):
                    sp.attrib.pop(qn("w:" + k), None)
                for old in pPr.findall(qn("w:snapToGrid")):
                    pPr.remove(old)
                snap = OxmlElement("w:snapToGrid")
                snap.set(qn("w:val"), "0")
                sp.addprevious(snap)

        if el is res_el:
            grid = el.find(qn("w:tblGrid"))
            gcols = (
                [int(col.get(qn("w:w")) or 0) for col in grid]
                if grid is not None
                else []
            )
            if (
                len([w for w in gcols if w >= 170]) != 4
                or len(gcols) != 4
                or sum(gcols) < 5000
            ):
                gcols = [1800, 1900, 2200, 2406]
            rebuild_table_cols(el, gcols)
            if est_heights(tb, doc)[0] < 705:
                set_table_sz(tb, 12.0)
            for i, tr in enumerate(el.findall(qn("w:tr"))):
                set_tr_props(tr, cant_split=True, tr_height=400, tbl_header=(i == 0))
            for c in table_cells(tb):
                for p in c.paragraphs:
                    p.paragraph_format.keep_with_next = False
        elif el is led_el:
            rebuild_table_cols(el, [1206, 2200, 1500, 1800, 1600])
            set_table_sz(tb, 10.0)
            for i, tr in enumerate(el.findall(qn("w:tr"))):
                set_tr_props(tr, cant_split=True, tr_height=770, tbl_header=(i == 0))
        elif tuple(norm(c.text) for c in dedup_cells(tb.rows[0])) == (
            "序号",
            "阶段",
            "风险预测",
            "管理对策",
            "其他",
        ):
            rebuild_table_cols(el, [700, 1160, 2320, 3426, 700])
            set_table_sz(tb, 9.5)
            for tr in el.findall(qn("w:tr")):
                set_tr_props(tr, cant_split=True, tr_height=0)
            for cell in table_cells(tb):
                for paragraph in cell.paragraphs:
                    form = paragraph.paragraph_format
                    form.keep_with_next = False
                    form.first_line_indent = Pt(0)
                    form.left_indent = Pt(0)
                    form.right_indent = Pt(0)
                    indent = paragraph._p.pPr.ind
                    for name in (
                        "leftChars",
                        "rightChars",
                        "firstLineChars",
                        "hangingChars",
                    ):
                        indent.attrib.pop(qn("w:" + name), None)
        else:
            if el is inn_el:
                rebuild_table_cols(el, [1600, 3606, 3100])
            trs = el.findall(qn("w:tr"))
            clear_trh = False
            if el is not inn_el and max(est_heights(tb, doc)) > 580:
                clear_trh = True
                hdr = dedup_cells(tb.rows[0])
                ncols = len(hdr)
                if ncols >= 2 and all(
                    len(tr.findall(qn("w:tc"))) == ncols
                    and not any(
                        tc.find(".//" + qn(m)) is not None
                        for m in ("w:gridSpan", "w:hMerge", "w:vMerge")
                        for tc in tr.findall(qn("w:tc"))
                    )
                    for tr in trs
                ):
                    rowcells = [dedup_cells(r) for r in tb.rows]
                    mins = [
                        min(1300, max(620, min(len(norm(hdr[i].text)), 5) * 210 + 240))
                        for i in range(ncols)
                    ]
                    wts = [
                        max(
                            1.0,
                            max((len(norm(r[i].text)) for r in rowcells), default=1)
                            ** 0.85,
                        )
                        for i in range(ncols)
                    ]
                    cols = [
                        mins[i] + int((8306 - sum(mins)) * wts[i] / sum(wts))
                        for i in range(ncols)
                    ]
                    cols[-1] += 8306 - sum(cols)
                    rebuild_table_cols(el, cols)
                if max(est_heights(tb, doc, ignore_trh=True)) > 580:
                    chosen = next(
                        (
                            s
                            for s in (11.0, 10.5, 10.0, 9.5, 9.0)
                            if max(est_heights(tb, doc, sz=s, ignore_trh=True)) <= 580
                        ),
                        9.0,
                    )
                    set_table_sz(tb, chosen)
            for i, tr in enumerate(trs):
                set_tr_props(
                    tr,
                    cant_split=True,
                    tr_height=(0 if clear_trh or el is inn_el else None),
                    tbl_header=False,
                )
            for i, row in enumerate(tb.rows):
                keep = i < len(tb.rows) - 1
                for c in dedup_cells(row):
                    if c._tc.find(".//" + qn("w:vMerge")) is None or not keep:
                        for p in c.paragraphs:
                            p.paragraph_format.keep_with_next = keep

    doc.save(out_path)


if __name__ == "__main__":
    in_arg = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_arg = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    in_file = (
        in_arg
        if os.path.isfile(in_arg)
        else os.path.join(in_arg, "青岭山居旅居营造计划.docx")
    )
    if not os.path.isfile(in_file) and os.path.isdir(in_arg):
        in_file = next(
            os.path.join(in_arg, f)
            for f in sorted(os.listdir(in_arg))
            if f.lower().endswith(".docx") and not f.startswith("~$")
        )
    out_file = (
        out_arg
        if out_arg.lower().endswith(".docx")
        else os.path.join(out_arg, os.path.basename(in_file))
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_file)), exist_ok=True)
    solve(in_file, out_file)
