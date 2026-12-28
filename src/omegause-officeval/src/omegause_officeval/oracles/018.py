"""Format the reading-room operations report and caption its figures and tables."""

import os
import re
import sys
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
WS_RE = re.compile(r"[\s\u3000]+")
FIG_CAP_RE = re.compile(r"^图\s*\d+[\s\u3000]*(.*)$")
TAB_CAP_RE = re.compile(r"^表\s*\d+[\s\u3000]*(.*)$")
ORIG_CHAP_RE = re.compile(r"^第([一二三四五六七八九十]+)[章节][\s\u3000、．.]*(.+)$")
ORIG_CN1_RE = re.compile(r"^([一二三四五六七八九十]+)[、．.][\s\u3000、．.]*(.+)$")
ORIG_CN2_RE = re.compile(r"^[（(]([一二三四五六七八九十]+)[)）][\s\u3000、．.]*(.+)$")
ORIG_AR_RE = re.compile(r"^(\d+)[\s\u3000]*[．.、)）]+[\s\u3000、．.]*(.+)$")
CN_DIGITS = "零一二三四五六七八九十"
CN_MAP = {c: i for i, c in enumerate("零一二三四五六七八九")}


def norm(s):
    return WS_RE.sub("", s or "")


def to_cn(n):
    return (
        CN_DIGITS[n]
        if n <= 10
        else (
            "十" + CN_DIGITS[n - 10]
            if n < 20
            else CN_DIGITS[n // 10] + "十" + (CN_DIGITS[n % 10] if n % 10 else "")
        )
    )


def parse_cn(s):
    if "十" not in s:
        return CN_MAP.get(s, 0)
    a, b = s.split("十", 1)
    return (CN_MAP.get(a, 1) if a else 1) * 10 + CN_MAP.get(b, 0)


def has_graphic(p_el):
    xml = p_el.xml
    return ("<w:drawing" in xml) or ("<w:pict" in xml) or ("<w:object" in xml)


def get_heading_sid(doc, level):
    styles_el = doc.styles.element
    targets = {f"heading {level}", f"标题 {level}"}
    for st in styles_el.findall(qn("w:style")):
        nm = st.find(qn("w:name"))
        if nm is not None and (nm.get(qn("w:val")) or "").lower() in targets:
            return st.get(qn("w:styleId"))
    sid = f"Heading{level}"
    st = OxmlElement("w:style")
    st.set(qn("w:type"), "paragraph")
    st.set(qn("w:styleId"), sid)
    nm = OxmlElement("w:name")
    nm.set(qn("w:val"), f"heading {level}")
    pPr = OxmlElement("w:pPr")
    ol = OxmlElement("w:outlineLvl")
    ol.set(qn("w:val"), str(level - 1))
    pPr.append(ol)
    st.extend([nm, pPr])
    styles_el.append(st)
    return sid


def set_para_text(para, text):
    for ch in list(para._p):
        if ch.tag == qn("w:r"):
            if has_graphic(ch):
                for t in list(ch.findall(qn("w:t"))):
                    ch.remove(t)
            else:
                para._p.remove(ch)
        elif ch.tag in (qn("w:hyperlink"), qn("w:ins"), qn("w:smartTag")):
            para._p.remove(ch)
    r = para.add_run(text)
    r._r.find(qn("w:t")).set(XML_SPACE, "preserve")


def set_p_props(
    p_el, sid=None, keep_style=False, jc=None, line=240, before_lines=None, before=0
):
    pPr = p_el.get_or_add_pPr()
    if not keep_style:
        for tag in ("w:pStyle", "w:outlineLvl", "w:numPr"):
            el = pPr.find(qn(tag))
            if el is not None:
                pPr.remove(el)
        if sid:
            ps = OxmlElement("w:pStyle")
            ps.set(qn("w:val"), sid)
            pPr.insert(0, ps)
    if jc is not None:
        jel = pPr.find(qn("w:jc"))
        if jel is None:
            jel = OxmlElement("w:jc")
            pPr.append(jel)
        jel.set(qn("w:val"), jc)
    sp = pPr.find(qn("w:spacing"))
    if sp is not None:
        pPr.remove(sp)
    sp = OxmlElement("w:spacing")
    sp.set(qn("w:line"), str(line))
    sp.set(qn("w:lineRule"), "auto")
    sp.set(qn("w:before"), str(before))
    sp.set(qn("w:after"), "0")
    if before_lines is not None:
        sp.set(qn("w:beforeLines"), str(before_lines))
    pPr.append(sp)


def iter_runs(el):
    for ch in el:
        if ch.tag == qn("w:r"):
            yield ch
        elif ch.tag in (qn("w:hyperlink"), qn("w:ins"), qn("w:smartTag")):
            yield from iter_runs(ch)


def format_runs(p_el, font_name, pt, bold=False):
    sz_val, b_val = str(int(round(pt * 2))), ("1" if bold else "0")
    for r in iter_runs(p_el):
        rPr = r.get_or_add_rPr()
        rf = rPr.find(qn("w:rFonts"))
        if rf is None:
            rf = OxmlElement("w:rFonts")
            rPr.insert(0, rf)
        for a in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            rf.attrib.pop(qn(a), None)
        for a in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
            rf.set(qn(a), font_name)
        for tag, val in (
            ("w:sz", sz_val),
            ("w:szCs", sz_val),
            ("w:b", b_val),
            ("w:bCs", b_val),
        ):
            el = rPr.find(qn(tag))
            if el is None:
                el = OxmlElement(tag)
                rPr.append(el)
            el.set(qn("w:val"), val)


def figure_subject(doc, graphic):
    # Labels transcribed from the supplied figures and the options in their embedded charts.
    subjects = {
        "image2.png": "空间动线图",
        "chart15.xml": "读者期望的服务点位置",
        "chart16.xml": "服务点配套选项偏好",
        "chart17.xml": "线上服务功能需求",
        "chart18.xml": "社区服务反馈与报名渠道",
        "image9.png": "读者希望兑换的服务与权益",
        "image10.jpeg": "阅读服务看板",
        "image11.jpeg": "客流趋势",
        "image12.jpeg": "资源配置图",
        "image13.jpeg": "社区共创关系图",
        "image14.jpeg": "空间动线图",
        "image15.jpeg": "客流趋势",
        "image16.jpeg": "阅读服务看板",
    }
    labels = []
    for node in graphic.iter():
        for key in (qn("r:embed"), qn("r:id")):
            rid = node.get(key)
            if rid in doc.part.rels:
                asset = doc.part.rels[rid].target_ref.rsplit("/", 1)[-1]
                label = subjects.get(asset)
                if label and label not in labels:
                    labels.append(label)
    return "与".join(labels)


def table_subject(table):
    rows = []
    for tr in table.findall(qn("w:tr"))[:3]:
        rows.append(
            [
                "".join(t.text or "" for t in c.iter(qn("w:t"))).strip()
                for c in tr.findall(qn("w:tc"))
            ]
        )
    headers = rows[0]
    samples = "、".join(row[0] for row in rows[1:] if row and row[0])
    if "自由度" in headers:
        return samples + "等指标的显著性检验"
    if "均值差" in headers:
        return samples + "等指标的组间比较"
    if "负责人" in headers:
        return "服务模块排班与资源配置"
    if "周期" in headers:
        return samples + "等运营指标的周期统计"
    if "执行要点" in headers:
        return samples + "等服务点的执行安排"
    if "运营说明" in headers:
        return samples + "等项目的运营安排"
    return "模型拟合指标及建议范围"


def solve(in_dir="/workspace/input", out_dir="/workspace/output"):
    target_name = "公共书房运营规划书.docx"
    in_path = os.path.join(in_dir, target_name)
    if not os.path.isfile(in_path):
        cands = sorted(
            f
            for f in os.listdir(in_dir)
            if f.lower().endswith(".docx") and not f.startswith("~$")
        )
        in_path, target_name = os.path.join(in_dir, cands[0]), cands[0]
    doc = Document(in_path)
    body = doc.element.body
    h_sids = {lvl: get_heading_sid(doc, lvl) for lvl in range(1, 6)}

    # 1. Figure captions
    paras = [Paragraph(c, doc) for c in body if c.tag == qn("w:p")]
    texts = [p.text or "" for p in paras]
    ch1_i = next((i for i, t in enumerate(texts) if ORIG_CHAP_RE.match(t.strip())), 1)
    g_idxs = [
        i
        for i, p in enumerate(paras)
        if has_graphic(p._p) and (i >= ch1_i or "<a:blip" in p._p.xml)
    ]
    c_idxs = [
        i
        for i, t in enumerate(texts)
        if i >= ch1_i and 0 < len(t.strip()) <= 60 and FIG_CAP_RE.match(t.strip())
    ]
    g_set, c_set, paired_g, paired_c = set(g_idxs), set(c_idxs), {}, {}
    for c in c_idxs:
        if c in g_set:
            paired_g[c], paired_c[c] = c, (c, False)
    for c in c_idxs:
        if c not in paired_c and (c - 1) in g_set and (c - 1) not in paired_g:
            paired_g[c - 1], paired_c[c] = c, (c - 1, False)
    for c in c_idxs:
        if c not in paired_c and (c + 1) in g_set and (c + 1) not in paired_g:
            paired_g[c + 1], paired_c[c] = c, (c + 1, True)
    for c in c_idxs:
        if c not in paired_c:
            for g in range(c - 2, max(-1, c - 6), -1):
                if g in c_set or (g in g_set and g in paired_g):
                    break
                if g in g_set:
                    paired_g[g], paired_c[c] = c, (g, False)
                    break
    for c in c_idxs:
        if (
            c not in paired_c
            and c + 2 < len(paras)
            and not texts[c + 1].strip()
            and (c + 1) not in g_set
        ):
            if (c + 2) in g_set and (c + 2) not in paired_g:
                paired_g[c + 2], paired_c[c] = c, (c + 2, True)

    fig_cap_els = set()
    for c, (g, move) in paired_c.items():
        if move:
            paras[g]._p.addnext(paras[c]._p)
        fig_cap_els.add(paras[c]._p)
    for c in c_idxs:
        if c not in paired_c and not has_graphic(paras[c]._p):
            body.remove(paras[c]._p)
    for g in g_idxs:
        if g not in paired_g:
            np = doc.add_paragraph()
            paras[g]._p.addnext(np._p)
            fig_cap_els.add(np._p)

    fig_no = 0
    for ch in list(body):
        if ch in fig_cap_els:
            fig_no += 1
            cp = Paragraph(ch, doc)
            m = FIG_CAP_RE.match((cp.text or "").strip())
            tp = m.group(1).strip() if m else ""
            if not tp:
                tp = figure_subject(doc, ch.getprevious())
            set_para_text(cp, f"图 {fig_no}  {tp}" if tp else f"图 {fig_no}")
            set_p_props(ch, jc="center", line=240)
            format_runs(ch, "宋体", 12, False)

    # 2. Table captions & table cells
    blocks = [c for c in body if c.tag in (qn("w:p"), qn("w:tbl"))]
    tab_cands = {
        c
        for c in blocks
        if c.tag == qn("w:p")
        and c not in fig_cap_els
        and 0 < len((Paragraph(c, doc).text or "").strip()) <= 60
        and TAB_CAP_RE.match((Paragraph(c, doc).text or "").strip())
    }
    tab_cap_els = set()
    for idx, c in enumerate(blocks):
        if c.tag != qn("w:tbl"):
            continue
        cap_el = None
        for j in range(idx - 1, -1, -1):
            if blocks[j].tag != qn("w:p"):
                break
            if not (Paragraph(blocks[j], doc).text or "").strip():
                continue
            if blocks[j] in tab_cands and blocks[j] not in tab_cap_els:
                cap_el = blocks[j]
            break
        if cap_el is None:
            for j in range(idx + 1, len(blocks)):
                if blocks[j].tag != qn("w:p"):
                    break
                if not (Paragraph(blocks[j], doc).text or "").strip():
                    continue
                if blocks[j] in tab_cands and blocks[j] not in tab_cap_els:
                    cap_el = blocks[j]
                    c.addprevious(cap_el)
                break
        if cap_el is None:
            cap_el = doc.add_paragraph()._p
            c.addprevious(cap_el)
        tab_cap_els.add(cap_el)
        for cell_p in c.iter(qn("w:p")):
            set_p_props(cell_p, keep_style=True, line=240)
            format_runs(cell_p, "宋体", 12, False)

    for c in tab_cands - tab_cap_els:
        if not has_graphic(c):
            body.remove(c)

    tab_no = 0
    for ch in list(body):
        if ch in tab_cap_els:
            tab_no += 1
            cp = Paragraph(ch, doc)
            m = TAB_CAP_RE.match((cp.text or "").strip())
            tp = m.group(1).strip() if m else ""
            if not tp:
                table = ch.getnext()
                while table is not None and table.tag != qn("w:tbl"):
                    table = table.getnext()
                tp = table_subject(table)
            set_para_text(cp, f"表 {tab_no}  {tp}" if tp else f"表 {tab_no}")
            set_p_props(ch, jc="center", line=240)
            format_runs(ch, "宋体", 12, False)
            cp.paragraph_format.keep_with_next = True

    # 3. Title, abstract, 5-level headings & body text
    paras = [Paragraph(c, doc) for c in body if c.tag == qn("w:p")]
    title_p = next((p for p in paras if (p.text or "").strip()), None)
    abs_p = next(
        (p for p in paras if "摘要" in norm(p.text) and len(norm(p.text)) <= 20), None
    )
    special = fig_cap_els | tab_cap_els
    if title_p is not None:
        special.add(title_p._p)
        set_p_props(title_p._p, keep_style=True, jc="center", line=240)
        format_runs(title_p._p, "宋体", 16, True)
    if abs_p is not None:
        special.add(abs_p._p)
        set_p_props(abs_p._p, keep_style=True, line=240)
        format_runs(abs_p._p, "黑体", 14, False)

    ch1_idx = next(
        (i for i, p in enumerate(paras) if ORIG_CHAP_RE.match((p.text or "").strip())),
        0,
    )
    cands = []
    for i, p in enumerate(paras):
        s = (p.text or "").strip()
        n = norm(s)
        if (
            i < ch1_idx
            or p._p in special
            or not n
            or len(n) > 40
            or n.endswith(("。", "，", "、"))
        ):
            cands.append(None)
        elif m := ORIG_CHAP_RE.match(s):
            cands.append(
                ("chap", parse_cn(m.group(1)), m.group(2).lstrip(" \t\u3000、．."))
            )
        elif m := ORIG_CN1_RE.match(s):
            cands.append(
                ("cn1", parse_cn(m.group(1)), m.group(2).lstrip(" \t\u3000、．."))
            )
        elif m := ORIG_CN2_RE.match(s):
            cands.append(
                ("cn2", parse_cn(m.group(1)), m.group(2).lstrip(" \t\u3000、．."))
            )
        elif m := ORIG_AR_RE.match(s):
            cands.append(("ar", int(m.group(1)), m.group(2).lstrip(" \t\u3000、．.")))
        else:
            cands.append(None)

    chap_starts = [i for i, c in enumerate(cands) if c and c[0] == "chap"] + [
        len(cands)
    ]
    chap_cn1 = {
        chap_starts[k]: any(
            cands[j] and cands[j][0] == "cn1"
            for j in range(chap_starts[k] + 1, chap_starts[k + 1])
        )
        for k in range(len(chap_starts) - 1)
    }

    c1 = c2 = c3 = c4 = c5 = prev_l4_ar = 0
    has_cn1 = has_cn2 = in_l5 = False
    l4_mode = None
    for i, p in enumerate(paras):
        if p._p in special or not (p.text or "").strip():
            continue
        if cands[i] is None:
            set_p_props(p._p, line=300, before_lines=50, before=120)
            format_runs(p._p, "宋体", 12, False)
            continue
        kind, raw_n, rest = cands[i]
        if kind == "chap":
            c1 += 1
            c2 = c3 = c4 = c5 = prev_l4_ar = 0
            has_cn1, has_cn2, l4_mode, in_l5, lvl = chap_cn1[i], False, None, False, 1
        elif has_cn1:
            if kind == "cn1":
                if l4_mode == "cn1" or (c2 > 0 and c3 > 0 and raw_n == 1):
                    l4_mode, c4, c5, lvl = "cn1", c4 + 1, 0, 4
                else:
                    c2, c3, c4, c5, prev_l4_ar = c2 + 1, 0, 0, 0, 0
                    has_cn2, l4_mode, in_l5, lvl = False, None, False, 2
            elif kind == "cn2":
                has_cn2, c3, c4, c5, prev_l4_ar, l4_mode, in_l5, lvl = (
                    True,
                    c3 + 1,
                    0,
                    0,
                    0,
                    None,
                    False,
                    3,
                )
            elif l4_mode == "cn1":
                c5, lvl = c5 + 1, 5
            elif not has_cn2:
                c3, c4, c5, lvl = c3 + 1, 0, 0, 3
            elif in_l5 or (c4 > 0 and raw_n <= prev_l4_ar):
                in_l5, c5, lvl = True, c5 + 1, 5
            else:
                c4, c5, prev_l4_ar, lvl = c4 + 1, 0, raw_n, 4
        elif kind == "cn2":
            c2, c3, c4, c5, lvl = c2 + 1, 0, 0, 0, 2
        else:
            c3, c4, c5, lvl = c3 + 1, 0, 0, 3

        txt = {
            1: f"{to_cn(c1)}、{rest}",
            2: f"（{to_cn(c2)}）{rest}",
            3: f"{c3}.{rest}",
            4: f"（{c4}）{rest}",
            5: f"{c5}）{rest}",
        }[lvl]
        set_para_text(p, txt)
        set_p_props(
            p._p, sid=h_sids[lvl], jc="left", line=300, before_lines=50, before=120
        )
        format_runs(
            p._p,
            "黑体" if lvl <= 2 else "宋体",
            15 if lvl == 1 else (14 if lvl == 2 else 12),
            False,
        )

    os.makedirs(out_dir, exist_ok=True)
    doc.save(os.path.join(out_dir, target_name))


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
