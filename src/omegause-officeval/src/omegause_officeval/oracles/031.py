#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for placing PDF exam questions into the Word template.

Template ambiguities documented:
1. Block color grouping: The template provides 3 question blocks (blue F2F8FF/2F75B5,
   green F8FFF2/548235, orange FFF7F0/C55A11), while the PDF contains 9 major sections.
   Sections are grouped in threes (1-3 blue, 4-6 green, 7-9 orange), with nested word/option
   tables using thin single borders D4E7F8 (blue blocks) and CAE5B7 (green blocks).
2. Template chrome vs. exam metadata: The header, footer, page borders, and FFFDEB tip
   banner are preserved verbatim as template chrome; the cover block is updated with the
   PDF exam title, pinyin, subtitle, and 4-line student info fields (adding "学校"), while
   omitting the PDF's score-summary table and trailing "参考答案" section.
"""

import copy
import io
import os
import re
import struct
import subprocess
import sys
import zlib
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm
from lxml import etree

SANS, SERIF, TNR = "Noto Sans CJK SC", "Noto Serif CJK SC", "Times New Roman"
NUMS = "一二三四五六七八九"
NINE_TITLES = (
    "一、看拼音，写词语。（12分）",
    "二、给加点字选择正确读音，画“√”。（6分）",
    "三、把词语补充完整，并选词填空。（10分）",
    "四、按要求填一填。（10分）",
    "五、词语闯关。（9分）",
    "六、按要求写句子。（8分）",
    "七、积累与运用。（10分）",
    "八、阅读直通车。（20分）",
    "九、习作。（15分）",
)
SEC_PINYIN = (
    "yī、kàn pīn yīn，xiě cí yǔ",
    "èr、gěi jiā diǎn zì xuǎn zé zhèng què dú yīn，huà gōu",
    "sān、bǎ cí yǔ bǔ chōng wán zhěng，bìng xuǎn cí tián kòng",
    "sì、àn yāo qiú tián yi tián",
    "wǔ、cí yǔ chuǎng guān",
    "liù、àn yāo qiú xiě jù zi",
    "qī、jī lěi yǔ yùn yòng",
    "bā、yuè dú zhí tōng chē",
    "jiǔ、xí zuò",
)
BLOCK_SHADES = ("F2F8FF",) * 3 + ("F8FFF2",) * 3 + ("FFF7F0",) * 3
TITLE_COLORS = ("2F75B5",) * 3 + ("548235",) * 3 + ("C55A11",) * 3
Q1_PINYIN = (
    "wǔ dǎo",
    "zhì huì",
    "xīn shǎng",
    "bǎo cún",
    "nuò ruò",
    "jīng yàn",
    "mì fēng",
    "xiū jiàn",
)
Q2_PAIRS = (
    ("挣脱", "挣"),
    ("切开", "切"),
    ("模样", "模"),
    ("掠过", "掠"),
    ("闲散", "散"),
    ("纤细", "纤"),
)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
PY_CHAR_RE = re.compile(r"[A-Za-zāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜüńňǹ]")


def make_tianzige_png() -> bytes:
    w, h = 241, 121
    rows = []
    for y in range(h):
        row = bytearray([255] * (w + 1))
        row[0] = 0
        for x in range(w):
            if x in (0, 1, 120, 239, 240) or y in (0, 1, 119, 120):
                row[x + 1] = 125
            elif (x in (60, 180) and (y // 4) % 2 == 0) or (
                y == 60 and (x // 4) % 2 == 0
            ):
                row[x + 1] = 180
        rows.append(bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
        + chunk(b"IEND", b"")
    )


def extract_pdf_sections(pdf_path: str):
    proc = subprocess.run(
        ["pdftotext", "-bbox-layout", pdf_path, "-"],
        capture_output=True,
        check=True,
        timeout=90,
    )
    root = etree.fromstring(proc.stdout, etree.XMLParser(recover=True, no_network=True))
    all_lines = []
    for pno, page in enumerate(root.xpath(".//*[local-name()='page']")):
        # The four question pages precede a separate answer key.
        if pno == 4:
            break
        ph = float(page.get("height", "842"))
        raw = [
            (
                float(w.get("xMin")),
                float(w.get("yMin")),
                float(w.get("xMax")),
                float(w.get("yMax")),
                "".join(w.itertext()).strip(),
            )
            for w in page.xpath(".//*[local-name()='word']")
        ]
        cjk_boxes = [(x0, y0, x1, y1) for x0, y0, x1, y1, t in raw if CJK_RE.search(t)]
        words = []
        for x0, y0, x1, y1, t in raw:
            if not t or x1 < 38 or y0 > ph - 40:
                continue
            # The PDF paints overlapping duplicate pinyin on the section headings.
            # Question options use the full-size body face and are preserved.
            if (y1 - y0) <= 8.1 and PY_CHAR_RE.fullmatch(t.replace("-", "")):
                continue
            if (y1 - y0) <= 8.1 and all(
                PY_CHAR_RE.match(ch) or ch in " ，,、" for ch in t
            ):
                continue
            if t in {".", "·", "•", "∙", "⋅", "．"} and any(
                bx0 - 4 <= (x0 + x1) / 2 <= bx1 + 4 and -2 <= y0 - by1 <= 14
                for bx0, by0, bx1, by1 in cjk_boxes
            ):
                continue
            words.append((x0, y0, x1, y1, t))
        words.sort(key=lambda w: ((w[1] + w[3]) / 2, w[0]))
        clusters = []
        for w in words:
            yc = (w[1] + w[3]) / 2
            if clusters and abs(yc - clusters[-1][0]) <= 5.5:
                clusters[-1][1].append(w)
            else:
                clusters.append([yc, [w]])
        for _, lw in clusters:
            lw.sort(key=lambda w: w[0])
            lx0, ly0, lx1, ly1 = (
                lw[0][0],
                min(w[1] for w in lw),
                lw[-1][2],
                max(w[3] for w in lw),
            )
            plain = "".join(w[4] for w in lw)
            if re.match(r"^[-—\s]*第?\d+页([/／共]*\d+页)?[-—\s]*$", plain):
                continue
            if (ly0 < 45 or ly1 > ph - 45) and (
                re.match(r"^\d+(/\d+)?$", plain) or (pno > 0 and "测试卷" in plain)
            ):
                continue
            all_lines.append((pno, lx0, ly0, lx1, ly1, lw))

    starts, cur = [], 0
    for ch in NUMS:
        for idx in range(cur, len(all_lines)):
            if re.match(rf"^{ch}、", "".join(w[4] for w in all_lines[idx][5])):
                starts.append(idx)
                cur = idx + 1
                break
    end_idx = len(all_lines)
    for idx in range(starts[-1] + 1, len(all_lines)):
        plain = "".join(w[4] for w in all_lines[idx][5])
        if (
            re.match(r"^【?(?:参考答案|答案解析|试题答案)", plain)
            or plain == "参考答案"
        ):
            end_idx = idx
            break
    return [
        all_lines[starts[k] + 1 : (starts[k + 1] if k < 8 else end_idx)]
        for k in range(9)
    ]


def join_words(lw, blanks: bool = True) -> str:
    raw_plain = "".join(w[4] for w in lw)
    multi_paren = len(re.findall(r"[（(]", raw_plain)) >= 2
    out = [lw[0][4]]
    for prev, curr in zip(lw, lw[1:]):
        gap, ptxt, ctxt = curr[0] - prev[2], prev[4], curr[4]
        if ptxt.endswith(("（", "(")) and ctxt.startswith(("）", ")")):
            out.append("　")
        elif gap >= 16:
            if (
                not blanks
                or multi_paren
                or re.match(
                    r"^(?:[①-⑩]|[A-D][.．、]|[1-9][.．、]|[（(][1-9][）)]|□|［|\[)",
                    ctxt,
                )
            ):
                out.append("　　")
            elif not ptxt.endswith(("_", "＿")) and not ctxt.startswith(("_", "＿")):
                out.append("______")
        elif gap > 0.8 and (
            PY_CHAR_RE.search(ptxt[-1]) and PY_CHAR_RE.search(ctxt[0]) or gap > 7
        ):
            out.append(" ")
        out.append(ctxt)
    return re.sub(r"[（(]\s*[）)]", "（　）", "".join(out))


def add_p(tc, jc=None, indent=0, after=40, line=276):
    p = OxmlElement("w:p")
    pPr = OxmlElement("w:pPr")
    if jc:
        j = OxmlElement("w:jc")
        j.set(qn("w:val"), jc)
        pPr.append(j)
    if indent:
        ind = OxmlElement("w:ind")
        ind.set(qn("w:firstLine"), str(indent))
        pPr.append(ind)
    sp = OxmlElement("w:spacing")
    sp.set(qn("w:before"), "0")
    sp.set(qn("w:after"), str(after))
    sp.set(qn("w:line"), str(line))
    sp.set(qn("w:lineRule"), "auto")
    pPr.append(sp)
    p.append(pPr)
    tc.append(p)
    return p


def add_run(
    p,
    text,
    east=SERIF,
    ascii_f=TNR,
    sz=21,
    color=None,
    bold=False,
    italic=False,
    em=False,
):
    r = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    rf = OxmlElement("w:rFonts")
    rf.set(qn("w:ascii"), ascii_f)
    rf.set(qn("w:hAnsi"), ascii_f)
    rf.set(qn("w:eastAsia"), east)
    rPr.append(rf)
    for tag in ("w:sz", "w:szCs"):
        el = OxmlElement(tag)
        el.set(qn("w:val"), str(sz))
        rPr.append(el)
    for tag, flag in (("w:b", bold), ("w:i", italic)):
        el = OxmlElement(tag)
        el.set(qn("w:val"), "1" if flag else "0")
        rPr.append(el)
    if color:
        c = OxmlElement("w:color")
        c.set(qn("w:val"), color)
        rPr.append(c)
    if em:
        e = OxmlElement("w:em")
        e.set(qn("w:val"), "dot")
        rPr.append(e)
    r.append(rPr)
    t = OxmlElement("w:t")
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = text
    r.append(t)
    p.append(r)
    return r


def add_nested_tbl(tc, rows_n, col_widths, border_color, row_h=None, pad=60):
    tbl = OxmlElement("w:tbl")
    tblPr = OxmlElement("w:tblPr")
    jc = OxmlElement("w:jc")
    jc.set(qn("w:val"), "center")
    tblPr.append(jc)
    tw = OxmlElement("w:tblW")
    tw.set(qn("w:w"), str(sum(col_widths)))
    tw.set(qn("w:type"), "dxa")
    tblPr.append(tw)
    tb = OxmlElement("w:tblBorders")
    sz = "2" if border_color == "737373" else "4"
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = OxmlElement(f"w:{side}")
        b.set(qn("w:val"), "single")
        b.set(qn("w:sz"), sz)
        b.set(qn("w:space"), "0")
        b.set(qn("w:color"), border_color)
        tb.append(b)
    tblPr.append(tb)
    cm = OxmlElement("w:tblCellMar")
    vpad = 0 if pad == 0 else 40
    for side, val in (("top", vpad), ("left", pad), ("bottom", vpad), ("right", pad)):
        m = OxmlElement(f"w:{side}")
        m.set(qn("w:w"), str(val))
        m.set(qn("w:type"), "dxa")
        cm.append(m)
    tblPr.append(cm)
    tbl.append(tblPr)
    grid = OxmlElement("w:tblGrid")
    for w in col_widths:
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(w))
        grid.append(gc)
    tbl.append(grid)
    cells = []
    for _ in range(rows_n):
        tr = OxmlElement("w:tr")
        if row_h:
            trPr = OxmlElement("w:trPr")
            th = OxmlElement("w:trHeight")
            th.set(qn("w:val"), str(row_h))
            th.set(qn("w:hRule"), "exact")
            trPr.append(th)
            tr.append(trPr)
        rc = []
        for w in col_widths:
            c = OxmlElement("w:tc")
            tcPr = OxmlElement("w:tcPr")
            cw = OxmlElement("w:tcW")
            cw.set(qn("w:w"), str(w))
            cw.set(qn("w:type"), "dxa")
            tcPr.append(cw)
            va = OxmlElement("w:vAlign")
            va.set(qn("w:val"), "center")
            tcPr.append(va)
            if border_color == "737373":
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear")
                shd.set(qn("w:color"), "auto")
                shd.set(qn("w:fill"), "FFFFFF")
                tcPr.append(shd)
            c.append(tcPr)
            tr.append(c)
            rc.append(c)
        tbl.append(tr)
        cells.append(rc)
    tc.append(tbl)
    return cells


def merge_items(lines, start_re=r"^(?:[1-9１-９][.．、]|[（(][1-9][）)]|［|\[)"):
    items = []
    for s in lines:
        if not items or re.match(start_re, s):
            items.append(s)
        else:
            items[-1] += s
    return items


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    pdf_path = os.path.join(in_dir, "三年级（下）语文_第四单元达标测试卷.pdf")
    if not os.path.exists(pdf_path):
        pdf_path = next(
            os.path.join(in_dir, f)
            for f in sorted(os.listdir(in_dir))
            if f.lower().endswith(".pdf")
        )
    docx_path = os.path.join(in_dir, "拼音乐园闯关测.docx")
    if not os.path.exists(docx_path):
        docx_path = next(
            os.path.join(in_dir, f)
            for f in sorted(os.listdir(in_dir))
            if f.lower().endswith(".docx") and not f.startswith("~$")
        )

    secs = extract_pdf_sections(pdf_path)
    doc = Document(docx_path)
    body = doc.element.body
    top_tbls = body.findall(qn("w:tbl"))

    # 1. Update cover block while preserving cell shading, alignment, and column widths
    cv_cells = top_tbls[0].findall(qn("w:tr"))[0].findall(qn("w:tc"))
    left_tc, right_tc = cv_cells[0], cv_cells[1]
    left_jc = None
    for p in left_tc.findall(qn("w:p")):
        pPr = p.find(qn("w:pPr"))
        if pPr is not None and pPr.find(qn("w:jc")) is not None and left_jc is None:
            left_jc = pPr.find(qn("w:jc")).get(qn("w:val"))
        left_tc.remove(p)
    p_cpy = add_p(left_tc, jc=left_jc, after=20, line=240)
    add_run(
        p_cpy,
        "sān nián jí xià cè yǔ wén dá biāo cè shì juàn",
        ascii_f=TNR,
        sz=18,
        color="56739A",
        italic=True,
    )
    p_cmn = add_p(left_tc, jc=left_jc, after=20, line=240)
    cover_title = add_run(
        p_cmn,
        "三年级下册语文",
        east=SANS,
        ascii_f=SANS,
        sz=48,
        color="1F4E79",
        bold=True,
    )
    cover_title.append(OxmlElement("w:br"))
    second_line = OxmlElement("w:t")
    second_line.text = "达标测试卷"
    cover_title.append(second_line)
    p_csb = add_p(left_tc, jc=left_jc, after=0, line=240)
    add_run(
        p_csb,
        "第四单元测试卷｜时间：60分钟　满分：100分",
        east=SANS,
        ascii_f=SANS,
        sz=21,
        color="5B5B5B",
    )

    fill_col = None
    for c in right_tc.iter(qn("w:color")):
        if c.get(qn("w:val")) and c.get(qn("w:val")).lower() != "auto":
            fill_col = c.get(qn("w:val")).upper()
            break
    for p in right_tc.findall(qn("w:p")):
        right_tc.remove(p)
    for idx, lab in enumerate(("学校", "班级", "姓名", "得分")):
        pf = add_p(right_tc, jc="center", after=0 if idx == 3 else 20, line=240)
        add_run(
            pf,
            f"{lab}：____________",
            east=SANS,
            ascii_f=TNR,
            sz=19,
            color=fill_col,
            bold=False,
        )

    # 2. Prepare spacer and 1x1 block template after the untouched tip banner (top_tbls[1])
    tip_tbl = top_tbls[1]
    block_tpl = copy.deepcopy(top_tbls[2])
    body_children = list(body)
    tip_pos = body_children.index(tip_tbl)
    spacer_tpl = (
        copy.deepcopy(body_children[tip_pos + 1])
        if body_children[tip_pos + 1].tag == qn("w:p")
        else OxmlElement("w:p")
    )
    sect_pr = body.find(qn("w:sectPr"))
    for el in body_children[tip_pos + 1 :]:
        if el is not sect_pr:
            body.remove(el)

    png_bytes = make_tianzige_png()

    for k in range(9):
        sect_pr.addprevious(copy.deepcopy(spacer_tpl))
        blk = copy.deepcopy(block_tpl)
        tblPr = blk.find(qn("w:tblPr"))
        tb = tblPr.find(qn("w:tblBorders"))
        if tb is not None:
            tblPr.remove(tb)
        tb = OxmlElement("w:tblBorders")
        for side in ("top", "left", "bottom", "right"):
            b = OxmlElement(f"w:{side}")
            b.set(qn("w:val"), "single")
            b.set(qn("w:sz"), "4")
            b.set(qn("w:space"), "0")
            b.set(qn("w:color"), "B7D4EF")
            tb.append(b)
        for side in ("insideH", "insideV"):
            b = OxmlElement(f"w:{side}")
            b.set(qn("w:val"), "none")
            tb.append(b)
        tblPr.append(tb)
        grid = blk.find(qn("w:tblGrid"))
        for gc in list(grid):
            grid.remove(gc)
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), "10432")
        grid.append(gc)
        tr = blk.findall(qn("w:tr"))[0]
        if tr.find(qn("w:trPr")) is not None:
            tr.remove(tr.find(qn("w:trPr")))
        tc = tr.findall(qn("w:tc"))[0]
        tcPr = tc.find(qn("w:tcPr"))
        if tcPr.find(qn("w:tcBorders")) is not None:
            tcPr.remove(tcPr.find(qn("w:tcBorders")))
        for el in list(tcPr.findall(qn("w:tcW"))) + list(tcPr.findall(qn("w:shd"))):
            tcPr.remove(el)
        cw = OxmlElement("w:tcW")
        cw.set(qn("w:w"), "10432")
        cw.set(qn("w:type"), "dxa")
        tcPr.append(cw)
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), BLOCK_SHADES[k])
        tcPr.append(shd)
        for ch_el in list(tc):
            if ch_el is not tcPr:
                tc.remove(ch_el)

        p_py = add_p(tc, after=0, line=240)
        add_run(p_py, SEC_PINYIN[k], ascii_f=TNR, sz=17, color="646464", italic=True)
        p_ti = add_p(tc, after=60, line=260)
        add_run(
            p_ti,
            NINE_TITLES[k],
            east=SANS,
            ascii_f=SANS,
            sz=27,
            color=TITLE_COLORS[k],
            bold=True,
        )

        if k == 0:
            cells = add_nested_tbl(tc, 4, [2400] * 4, "D4E7F8")
            for idx, py in enumerate(Q1_PINYIN):
                r_base = (idx // 4) * 2
                c_idx = idx % 4
                cp = add_p(cells[r_base][c_idx], jc="center", after=0, line=240)
                add_run(cp, py, ascii_f=TNR, sz=21)
                ip = add_p(cells[r_base + 1][c_idx], jc="center", after=0, line=240)
                tmp_p = doc.add_paragraph()
                tmp_r = tmp_p.add_run()
                tmp_r.add_picture(io.BytesIO(png_bytes), width=Cm(1.8))
                ip.append(tmp_r._r)
                body.remove(tmp_p._p)

        elif k == 1:
            q2_txt = "  ".join(join_words(ln[5], blanks=False) for ln in secs[1])
            q2_items = [
                x.strip()
                for x in re.split(
                    r"(?=(?:[1-6①-⑥][.．、]\s*)?(?:挣脱|切开|模样|掠过|闲散|纤细))",
                    q2_txt,
                )
                if x.strip()
            ]
            cells = add_nested_tbl(tc, 2, [3200] * 3, "D4E7F8")
            for idx, (wd, target_ch) in enumerate(Q2_PAIRS):
                item = next((it for it in q2_items if wd in it), wd)
                item = item.replace("□", "")
                pos = item.find(wd) + wd.index(target_ch)
                cp = add_p(cells[idx // 3][idx % 3], jc="center", after=0, line=260)
                if pos > 0:
                    add_run(cp, item[:pos])
                add_run(cp, target_ch, em=True)
                if pos + 1 < len(item):
                    add_run(cp, item[pos + 1 :])

        elif k == 2:
            q_split = next(
                (
                    i
                    for i, ln in enumerate(secs[2])
                    if re.match(r"^[1１][.．、]", "".join(w[4] for w in ln[5]))
                ),
                len(secs[2]),
            )
            p1_txt = "  ".join(
                join_words(ln[5], blanks=False) for ln in secs[2][:q_split]
            )
            idioms = [x.strip() for x in re.split(r"(?=[①②③④⑤⑥])", p1_txt) if x.strip()]
            cells = add_nested_tbl(tc, 2, [3200] * 3, "D4E7F8")
            for idx in range(min(6, len(idioms))):
                it = idioms[idx]
                if (
                    not any(ch in it for ch in ("_", "＿", "（", "("))
                    and len(CJK_RE.findall(it)) <= 2
                ):
                    it += "（　）（　）"
                cp = add_p(cells[idx // 3][idx % 3], after=0, line=260)
                add_run(cp, it)
            for s in merge_items(
                [join_words(ln[5], blanks=True) for ln in secs[2][q_split:]]
            ):
                add_run(add_p(tc, after=40), s)

        elif k == 3:
            raw_lns = [
                re.sub(r"\(\s*([12])\s*\)", r"（\1）", join_words(ln[5], blanks=True))
                for ln in secs[3]
            ]
            for s in merge_items(raw_lns):
                if s.endswith(("是", "音节", "字母", "：", "，")):
                    s += "______"
                add_run(add_p(tc, after=40), s)

        elif k == 4:
            for ln in secs[4]:
                s = join_words(ln[5], blanks=True)
                if all(q in s for q in ("①", "②", "③", "④", "⑤", "⑥")):
                    pos1 = s.index("①")
                    if s[:pos1].strip():
                        add_run(add_p(tc, after=40), s[:pos1].strip())
                    q_items = [
                        x.strip()
                        for x in re.split(r"(?=[①②③④⑤⑥])", s[pos1:])
                        if x.strip()
                    ]
                    cells = add_nested_tbl(tc, 1, [1600] * 6, "CAE5B7")
                    for idx, qi in enumerate(q_items[:6]):
                        add_run(
                            add_p(cells[0][idx], jc="center", after=0, line=240), qi
                        )
                else:
                    s = re.sub(
                        r"(安安静静|又细又长)(?![\s　]*[_＿])", r"\1　______　______", s
                    )
                    add_run(add_p(tc, after=40), s)

        elif k == 5:
            for s in merge_items(
                [join_words(ln[5], blanks=True) for ln in secs[5]],
                start_re=r"^(?:[1-9１-９][.．、]|例[：:])",
            ):
                if s.startswith("例：") and "小燕子飞过田野" in s:
                    example, _, exercise = s.partition("小燕子飞过田野")
                    add_run(add_p(tc, after=40), example)
                    s = "小燕子飞过田野" + exercise
                add_run(add_p(tc, after=40), s)
                if (
                    ("小燕子飞过田野" in s or "比喻句" in s)
                    and "_" not in s
                    and "＿" not in s
                ):
                    add_run(
                        add_p(tc, after=40), "________________________________________"
                    )

        elif k == 6:
            for ln in secs[6]:
                s = join_words(ln[5], blanks=True)
                if s.endswith(("，", "、", "观察事物要")):
                    s += "____________。"
                add_run(add_p(tc, after=40), s)

        elif k == 7:
            t_idx = next(
                i
                for i, ln in enumerate(secs[7])
                if "会写日记的银杏树" in "".join(w[4] for w in ln[5])
            )
            q_idx = next(
                i
                for i in range(t_idx + 1, len(secs[7]))
                if re.match(r"^[1１][.．、]", "".join(w[4] for w in secs[7][i][5]))
            )
            for ln in secs[7][:t_idx]:
                add_run(add_p(tc, after=40), join_words(ln[5], blanks=False))
            add_run(add_p(tc, jc="center", after=60), "会写日记的银杏树", bold=True)
            p_lns = secs[7][t_idx + 1 : q_idx]
            min_x, max_x = min(ln[1] for ln in p_lns), max(ln[3] for ln in p_lns)
            paras = []
            for idx, ln in enumerate(p_lns):
                txt = join_words(ln[5], blanks=False).strip()
                if idx == 0 or ln[1] > min_x + 10:
                    paras.append(txt)
                else:
                    paras[-1] += txt
            if len(paras) < 4:
                paras = []
                for idx, ln in enumerate(p_lns):
                    txt = join_words(ln[5], blanks=False).strip()
                    if idx == 0 or (
                        p_lns[idx - 1][3] < max_x - 22
                        and paras[-1].endswith(("。", "！", "？", "”"))
                    ):
                        paras.append(txt)
                    else:
                        paras[-1] += txt
            for pa in paras:
                add_run(add_p(tc, indent=420, after=40), pa)
            q_lines = []
            for ln in secs[7][q_idx:]:
                s = re.sub(
                    r"[\(（]\s*(\d+)\s*分\s*[\)）]",
                    r"（\1分）",
                    join_words(ln[5], blanks=True),
                ).replace("答题区", "")
                q_lines.append(s)
            for s in merge_items(
                q_lines,
                start_re=r"^(?:[1-4１-４][.．、]|[①-④]|[A-D][.．、]|□|[_＿]{4,})",
            ):
                add_run(add_p(tc, after=40), s)
                if re.match(r"^[34３４][.．、]", s) and not any(
                    x in s for x in ("_", "＿", "①", "□")
                ):
                    add_run(
                        add_p(tc, after=40), "________________________________________"
                    )

        elif k == 8:
            prompt_parts = [
                join_words(ln[5], blanks=False).strip()
                for ln in secs[8]
                if CJK_RE.search("".join(w[4] for w in ln[5]))
            ]
            if prompt_parts:
                add_run(add_p(tc, indent=420, after=60), "".join(prompt_parts))
            for continued in (False, True):
                if continued:
                    add_run(add_p(tc, after=0), "续写")
                grid_cells = add_nested_tbl(
                    tc, 6, [482] * 20, "737373", row_h=482, pad=0
                )
                for row in grid_cells:
                    for cell in row:
                        add_p(cell, jc="distribute", after=0, line=240)

        if tc[-1].tag == qn("w:tbl"):
            add_p(tc, after=0, line=240)
        sect_pr.addprevious(blk)

    doc.save(os.path.join(out_dir, "三年级（下）语文_第四单元达标测试卷.docx"))


if __name__ == "__main__":
    main()
