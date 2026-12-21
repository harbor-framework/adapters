#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Deterministic reference solver for converting 澜桥市高三英语试题.pdf to Word (.docx)
styled after 周测二_高三英语试题.docx.

Template ambiguities documented from 周测二_高三英语试题.docx vs. 澜桥市高三英语试题.pdf:
1. Cover layout: 周测二 has only 2 cover lines, whereas 澜桥市 has 4 cover items
   (top-left "绝密★启用前" in 12pt bold, followed by 3 centered 14pt bold title/date lines).
2. Heading punctuation: 周测二 mixes ASCII parentheses "()" and colon "：" in section headers;
   澜桥市 standardizes all 6 section headers to full-width "（）", "；", and "，".
3. Elements absent from 周测二:
   - Passage A contains a 5x5 schedule table (centered, 12pt, 0.5pt #777777 single borders,
     bold light-grey #E7E6E6 header row, unshaded data cells, vertical center alignment).
   - Writing Section 1 includes an epigraph quote and attribution, formatted as two separate
     horizontally centered paragraphs with zero indentation.
   - Writing Section 2 provides both Paragraph 1 and Paragraph 2 opening lines (周测二 preview
     only showed Paragraph 1), each bold and followed by a full-width underlined answer area.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree

COVER_ITEMS = [
    "绝密★启用前",
    "澜桥市2026年高三年级第二学期质量检测",
    "英语试题",
    "2026年6月",
]
SEC_TITLES = [
    "第一节（共15小题；每小题2.5分，满分37.5分）",
    "第二节（共5小题；每小题2.5分，满分12.5分）",
    "第一节（共15小题；每小题1分，满分15分）",
    "第二节（共10小题；每小题1.5分，满分15分）",
    "第一节（满分15分）",
    "第二节（满分25分）",
]
TABLE_HEADER = ["Programme", "Date (2026)", "Time", "Fee (credits)", "Main focus"]
STORY_STARTS = [
    "It was the week before the final mock examination",
    "On Friday afternoon, our teacher announced",
    "Still, I took a blank card",
    "After school, I was asked to deliver the cards",
    "I thanked him and noticed the notebook in his hand",
]
COMMON_SHORT = {
    "a",
    "an",
    "of",
    "to",
    "in",
    "is",
    "it",
    "be",
    "on",
    "at",
    "as",
    "by",
    "or",
    "if",
    "so",
    "no",
    "do",
    "we",
    "he",
    "me",
    "my",
    "us",
    "up",
    "I",
    "A",
    "No",
    "Do",
    "It",
    "He",
    "We",
    "So",
    "id",
    "ok",
}
KEEP_HYPHEN = {
    "self",
    "well",
    "long",
    "short",
    "high",
    "low",
    "full",
    "part",
    "old",
    "new",
    "non",
    "co",
    "ex",
    "all",
    "half",
    "hand",
    "hands",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "first",
    "second",
    "third",
    "real",
    "open",
    "mind",
    "time",
    "school",
    "world",
    "life",
    "heart",
    "hard",
    "easy",
    "free",
    "cross",
    "step",
    "face",
    "up",
    "down",
    "over",
    "under",
    "mid",
    "pre",
    "post",
    "re",
    "anti",
    "multi",
    "inter",
    "semi",
}
WIDE_RE = re.compile(
    r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff01-\uff60]"
)


def _load_dict_words():
    for path in ("/usr/share/dict/words", "/usr/dict/words"):
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                return {w.strip().lower() for w in f if w.strip()}
    return set()


DICT_WORDS = _load_dict_words()


def clean_text(s):
    s = (s or "").replace("\u00a0", " ").replace("\u3000", " ")
    s = re.sub(r" {2,}", " ", s).strip()
    s = re.sub(r"(^|[\s\t])([A-G])\.([^\s\d])", r"\1\2. \3", s)
    while True:
        s2 = re.sub(
            r"\b([a-z]{3,}) ([a-z]{1,2})\b",
            lambda m: (
                m.group(0) if m.group(2) in COMMON_SHORT else m.group(1) + m.group(2)
            ),
            s,
        )
        if s2 == s:
            break
        s = s2
    return re.sub(r" {2,}", " ", s).strip()


def w_max_pt(s):
    w_lin = sum(12.0 if WIDE_RE.match(c) else (3.0 if c == " " else 6.0) for c in s)
    w_win = sum(
        12.0
        if WIDE_RE.match(c)
        else (3.0 if c == " " else (8.5 if c.isupper() else 5.8))
        for c in s
    )
    return max(w_lin, w_win)


def join_words(words):
    if (
        words
        and all(set(w[4]) <= {"_"} for w in words)
        and sum(len(w[4]) for w in words) >= 10
    ):
        return "_" * 86
    toks = []
    for x0, y0, x1, y1, t in words:
        if re.fullmatch(r"_{2,}", t):
            continue
        m = re.fullmatch(r"_*(\d{2})_*", t)
        if m and 36 <= int(m.group(1)) <= 65:
            t = m.group(1)
        toks.append((x0, y0, x1, y1, t))
    if not toks:
        return ""
    out = toks[0][4]
    for i in range(1, len(toks)):
        px0, _, px1, _, pt = toks[i - 1]
        cx0, _, cx1, _, ct = toks[i]
        dx = cx0 - px1
        if (
            dx <= 1.3
            and not (re.search(r"[.?!:;]$", pt) and re.match(r"^[A-Za-z]", ct))
            and not (re.fullmatch(r"\d{2}", pt) or re.fullmatch(r"\d{2}", ct))
        ):
            out += ct
        elif WIDE_RE.match(pt[-1]) and WIDE_RE.match(ct[0]) and dx <= 10.0:
            out += ct
        elif pt[-1] in "([“‘" or (
            ct[0] in ".,;:?!)”’%" and not re.match(r"^[A-G]\.", ct)
        ):
            out += ct
        else:
            out += " " + ct
    return clean_text(out)


def extract_pdf_lines(pdf_path):
    xml_bytes = subprocess.check_output(["pdftotext", "-bbox", pdf_path, "-"])
    root = etree.fromstring(xml_bytes, etree.XMLParser(recover=True, no_network=True))
    all_lines = []
    for pg_idx, pg in enumerate(root.xpath("//*[local-name()='page']")):
        pw, ph = float(pg.get("width", "595.3")), float(pg.get("height", "841.9"))
        raw = []
        for w in pg.xpath(".//*[local-name()='word']"):
            txt = (w.text or "").strip()
            if txt:
                raw.append(
                    (
                        float(w.get("xMin")),
                        float(w.get("yMin")),
                        float(w.get("xMax")),
                        float(w.get("yMax")),
                        txt,
                    )
                )
        mid_w = [w for w in raw if ph * 0.14 < w[1] < ph * 0.86]
        mid_x = pw / 2.0
        cross = sum(1 for w in mid_w if w[0] < mid_x - 4 and w[2] > mid_x + 4)
        left_n = sum(1 for w in mid_w if (w[0] + w[2]) / 2 < mid_x)
        two_col = cross == 0 and left_n > 40 and (len(mid_w) - left_n) > 40
        cols = []
        if two_col:
            if pg_idx == 0:
                ban_y = max(
                    (
                        w[3]
                        for w in raw
                        if w[1] < ph * 0.28 and w[0] < mid_x - 4 and w[2] > mid_x + 4
                    ),
                    default=0.0,
                )
                if ban_y > 0:
                    cols.append([w for w in raw if w[3] <= ban_y + 2])
                rem = [w for w in raw if w[3] > ban_y + 2]
            else:
                rem = raw
            cols.append([w for w in rem if (w[0] + w[2]) / 2 < mid_x])
            cols.append([w for w in rem if (w[0] + w[2]) / 2 >= mid_x])
        else:
            cols.append(raw)

        for c_idx, c_words in enumerate(cols):
            if not c_words:
                continue
            c_words.sort(key=lambda w: ((w[1] + w[3]) / 2.0, w[0]))
            grouped = []
            for w in c_words:
                yc, h = (w[1] + w[3]) / 2.0, max(w[3] - w[1], 8.0)
                if grouped and abs(yc - grouped[-1][0]) <= max(
                    4.5, grouped[-1][1] * 0.48
                ):
                    g = grouped[-1][2]
                    g.append(w)
                    grouped[-1][0] = sum((x[1] + x[3]) / 2.0 for x in g) / len(g)
                else:
                    grouped.append([yc, h, [w]])
            yg = (pg_idx * 3 + c_idx) * 10000.0
            col_lines = []
            for _, _, lw in grouped:
                lw.sort(key=lambda w: (w[0] + w[2]) / 2.0)
                y0, y1 = min(w[1] for w in lw), max(w[3] for w in lw)
                raw_join = re.sub(r"\s+", "", "".join(w[4] for w in lw))
                if y0 > ph * 0.88 and (
                    re.search(r"第\d+页|共\d+页|\d+/\d+|英语试题", raw_join)
                    or re.fullmatch(r"[-—–]?\d{1,2}[-—–]?", raw_join)
                ):
                    continue
                if (
                    pg_idx > 0
                    and y1 < ph * 0.08
                    and (
                        re.search(r"第\d+页|共\d+页", raw_join)
                        or raw_join
                        in (
                            "英语试题",
                            "高三英语",
                            "澜桥市2026年高三年级第二学期质量检测",
                        )
                    )
                ):
                    continue
                t = join_words(lw)
                if not t:
                    continue
                col_lines.append(
                    {
                        "kind": "LINE",
                        "words": lw,
                        "text": t,
                        "x0": min(w[0] for w in lw),
                        "x1": max(w[2] for w in lw),
                        "y0": yg + y0,
                        "y1": yg + y1,
                    }
                )
            long_x0 = sorted(ln["x0"] for ln in col_lines if len(ln["text"]) > 35)
            c_left = (
                long_x0[max(0, len(long_x0) // 10)]
                if long_x0
                else min((ln["x0"] for ln in col_lines), default=36.0)
            )
            for ln in col_lines:
                ln["col_left"] = c_left
                all_lines.append(ln)
    return all_lines


def read_passage(pages, prompt, ending_pattern, with_choices=False):
    """Read the English text in visual order and separate interleaved option rows."""
    start = pages.index(prompt)
    ending = re.search(ending_pattern, pages[start:])
    if ending is None:
        raise ValueError(f"Cannot locate the end of the passage starting with {prompt}")
    options = {}
    paragraphs = []
    current = []
    option_row = re.compile(
        r"^(4[1-9]|5[0-5])\.\s+A\.\s+(.*?)\s+B\.\s+(.*?)\s+C\.\s+(.*?)\s+D\.\s+(.*)$"
    )
    for line in pages[start : start + ending.start()].split("\n"):
        line = line.strip().lstrip("\f")
        match = option_row.fullmatch(line) if with_choices else None
        if match:
            options[int(match[1])] = match.groups()[1:]
        if not line or match:
            if current:
                paragraphs.append(" ".join(current))
                current.clear()
        elif re.match(r"^[A-Za-z0-9“\"]", line):
            current.append(line)
    if current:
        paragraphs.append(" ".join(current))
    if with_choices and sorted(options) != list(range(41, 56)):
        raise ValueError("The cloze passage must include all 15 option rows")
    for i, first in enumerate(paragraphs[:-1]):
        if not re.search(r"[.!?][”\"]?$", first):
            paragraphs[i + 1] = first + " " + paragraphs[i + 1]
            paragraphs[i] = ""
    return [clean_text(t) for t in paragraphs if t], options


def extract_table_in_place(lines):
    hi = next(
        (
            i
            for i, ln in enumerate(lines)
            if all(
                k in ln["text"] for k in ("Programme", "Date", "Time", "Fee", "Main")
            )
        ),
        None,
    )
    if hi is None:
        return lines
    hw = lines[hi]["words"]
    starts = []
    for kw in ("Programme", "Date", "Time", "Fee", "Main"):
        idx = next(k for k, w in enumerate(hw) if kw in w[4])
        starts.append(idx)
    starts.append(len(hw))
    hx0 = [min(w[0] for w in hw[starts[c] : starts[c + 1]]) for c in range(5)]
    hx1 = [max(w[2] for w in hw[starts[c] : starts[c + 1]]) for c in range(5)]
    hxc = [(hx0[c] + hx1[c]) / 2.0 for c in range(5)]

    cand_end = next(
        (j for j in range(hi + 1, len(lines)) if re.match(r"^21\.", lines[j]["text"])),
        min(hi + 25, len(lines)),
    )
    time_band = (hx0[2] - 22.0, hx1[2] + 22.0)
    anchors = []
    tbl_end = cand_end
    for j in range(hi + 1, cand_end):
        lw = lines[j]["words"]
        has_time = any(time_band[0] <= (w[0] + w[2]) / 2.0 <= time_band[1] for w in lw)
        bridges = sum(
            1
            for a, b in zip(lw, lw[1:])
            if b[0] - a[2] < 5.5
            and any(a[2] < (hx1[c] + hx0[c + 1]) / 2.0 < b[0] for c in range(4))
        )
        if len(anchors) >= 4:
            dy = lines[j]["y0"] - lines[j - 1]["y1"]
            if bridges >= 1 or (0 < dy < 5000 and dy > 11.0):
                tbl_end = j
                break
        if has_time and bridges == 0:
            anchors.append(j)

    all_tw = [w for ln in lines[hi:tbl_end] for w in ln["words"]]
    split_x = []
    for c in range(4):
        ivs = sorted(
            (w[0], w[2])
            for w in all_tw
            if hxc[c] - 10.0 <= (w[0] + w[2]) / 2.0 <= hxc[c + 1] + 10.0
        )
        ivs.append((hx0[c], hxc[c]))
        ivs.append((hxc[c + 1], hx1[c + 1]))
        ivs.sort()
        merged = [list(ivs[0])]
        for a, b in ivs[1:]:
            if a <= merged[-1][1] + 3.0:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        best = max(
            (
                (
                    merged[k + 1][0] - merged[k][1],
                    (merged[k][1] + merged[k + 1][0]) / 2.0,
                )
                for k in range(len(merged) - 1)
            ),
            default=(0.0, (hx1[c] + hx0[c + 1]) / 2.0),
        )
        split_x.append(best[1])

    def col_of(w):
        xc = (w[0] + w[2]) / 2.0
        for c, sx in enumerate(split_x):
            if xc < sx:
                return c
        return 4

    body_lines = lines[hi + 1 : tbl_end]
    ay = []
    for ac in (2, 3, 1):
        ys = [
            (ln["y0"] + ln["y1"]) / 2.0
            for ln in body_lines
            if any(col_of(w) == ac for w in ln["words"])
        ]
        if len(ys) == 4:
            ay = ys
            break
    if len(ay) != 4:
        by_all = [(ln["y0"] + ln["y1"]) / 2.0 for ln in body_lines]
        gaps = sorted(
            ((by_all[k + 1] - by_all[k], k) for k in range(len(by_all) - 1)),
            reverse=True,
        )[:3]
        ks = sorted(k for _, k in gaps)
        row_splits = [(by_all[k] + by_all[k + 1]) / 2.0 for k in ks]
    else:
        by_all = [(ln["y0"] + ln["y1"]) / 2.0 for ln in body_lines]
        if min(by_all) >= ay[0] - 3.0:
            row_splits = [ay[1] - 3.0, ay[2] - 3.0, ay[3] - 3.0]
        else:
            row_splits = []
            for r in range(3):
                sub = sorted(
                    set(
                        [ay[r], ay[r + 1]]
                        + [y for y in by_all if ay[r] - 1.0 <= y <= ay[r + 1] + 1.0]
                    )
                )
                _, mid = max(
                    (sub[k + 1] - sub[k], (sub[k] + sub[k + 1]) / 2.0)
                    for k in range(len(sub) - 1)
                )
                row_splits.append(mid)

    def row_of(yc):
        for r, sy in enumerate(row_splits):
            if yc < sy:
                return r
        return 3

    cells = [[[] for _ in range(5)] for _ in range(4)]
    for ln in body_lines:
        ri = row_of((ln["y0"] + ln["y1"]) / 2.0)
        by_col = [[] for _ in range(5)]
        for w in ln["words"]:
            by_col[col_of(w)].append(w)
        for ci in range(5):
            if by_col[ci]:
                cells[ri][ci].append(join_words(by_col[ci]))

    rows = [list(TABLE_HEADER)]
    for ri in range(4):
        rows.append([clean_text(" ".join(cells[ri][ci])) for ci in range(5)])
    return lines[:hi] + [{"kind": "TABLE", "rows": rows}] + lines[tbl_end:]


def join_wrapped(prev_s, next_s):
    m = re.search(r"([A-Za-z]{2,})-$", prev_s)
    if m and re.match(r"^[a-z]", next_s):
        w1 = m.group(1)
        w2 = re.match(r"^[a-z]+", next_s).group(0)
        if w1.lower() not in KEEP_HYPHEN and (
            not DICT_WORDS
            or (w1 + w2).lower() in DICT_WORDS
            or w1.lower() not in DICT_WORDS
        ):
            return clean_text(prev_s[:-1] + next_s)
        return clean_text(prev_s + next_s)
    if prev_s and next_s and WIDE_RE.match(prev_s[-1]) and WIDE_RE.match(next_s[0]):
        return clean_text(prev_s + next_s)
    return clean_text(prev_s + " " + next_s)


def merge_prose_lines(p_lines, has_indent_style):
    if not p_lines:
        return []
    gaps = [
        p_lines[i]["y0"] - p_lines[i - 1]["y1"]
        for i in range(1, len(p_lines))
        if 0 < p_lines[i]["y0"] - p_lines[i - 1]["y1"] < 200
    ]
    med_g = sorted(gaps)[len(gaps) // 2] if gaps else 4.0
    max_x1 = max((ln["x1"] for ln in p_lines), default=500.0)
    paras = []
    for i, ln in enumerate(p_lines):
        t = ln["text"]
        if i == 0:
            paras.append(t)
            continue
        if has_indent_style:
            is_new = (ln["x0"] - ln["col_left"]) >= 9.0
        else:
            dy = ln["y0"] - p_lines[i - 1]["y1"]
            is_new = (0 < dy < 200 and dy > med_g + 2.5) or (
                p_lines[i - 1]["x1"] < max_x1 - 45
                and bool(re.search(r'[.?!"”’]$', paras[-1]))
            )
        if is_new:
            paras.append(t)
        else:
            paras[-1] = join_wrapped(paras[-1], t)
    return [clean_text(p) for p in paras if p.strip()]


def parse_options_seq(opt_lines, labels, strip_qno=False):
    buckets = {lb: [] for lb in labels}
    cur_cols = []
    nxt = 0
    for li, ln in enumerate(opt_lines):
        words = list(ln["words"])
        if li == 0 and strip_qno and words:
            m0 = re.match(r"^\d{1,2}\.(.*)$", words[0][4])
            if m0:
                rem = m0.group(1).strip()
                words = (
                    [(words[0][0], words[0][1], words[0][2], words[0][3], rem)]
                    if rem
                    else []
                ) + words[1:]
        line_cols = []
        expanded = []
        for x0, y0, x1, y1, wt in words:
            if nxt < len(labels):
                m = re.match(r"^(" + labels[nxt] + r")\.(.*)$", wt)
                if m:
                    lb, rest = m.group(1), m.group(2).strip()
                    line_cols.append((lb, x0))
                    nxt += 1
                    if rest:
                        expanded.append((x0 + 8.0, y0, x1, y1, rest))
                    continue
            expanded.append((x0, y0, x1, y1, wt))
        if line_cols:
            cur_cols = line_cols
        if not cur_cols:
            continue
        col_words = {lb: [] for lb, _ in cur_cols}
        for w in expanded:
            chosen = cur_cols[0][0]
            for lb, lx in cur_cols:
                if w[0] >= lx - 12.0:
                    chosen = lb
            col_words[chosen].append(w)
        for lb, _ in cur_cols:
            if col_words[lb]:
                seg = join_words(col_words[lb])
                buckets[lb].append(seg)
    return [clean_text(" ".join(buckets[lb])) for lb in labels]


def split_writing_items(lines):
    out = []
    for ln in lines:
        raw = ln["text"]
        indented = (ln["x0"] - ln["col_left"]) >= 9.0
        m_note = re.match(r"^(注意[：:]?)\s*(.+)$", raw)
        segs = [m_note.group(1), m_note.group(2)] if m_note else [raw]
        expanded = []
        for sg in segs:
            parts = re.split(r"(?<=[；;。：:\s])(?=[（(]\s*[1-9]\s*[）)])", sg)
            expanded.extend(p.strip() for p in parts if p.strip())
        for k, sg in enumerate(expanded):
            if re.fullmatch(r"注意[：:]?", sg):
                out.append(("NOTE", "注意："))
            elif re.match(r"^[（(]\s*[1-9]\s*[）)]", sg):
                out.append(("ITEM", clean_text(sg)))
            elif out and out[-1][0] in ("PROMPT", "ITEM") and k == 0 and not indented:
                out[-1] = (out[-1][0], join_wrapped(out[-1][1], sg))
            else:
                out.append(("PROMPT", clean_text(sg)))
    return out


def setup_docx(doc):
    sect = doc.sections[0]
    pgSz = sect._sectPr.find(qn("w:pgSz"))
    pgSz.set(qn("w:w"), "11906")
    pgSz.set(qn("w:h"), "16838")
    if qn("w:orient") in pgSz.attrib:
        del pgSz.attrib[qn("w:orient")]
    pgMar = sect._sectPr.find(qn("w:pgMar"))
    for k in ("top", "bottom", "left", "right"):
        pgMar.set(qn("w:" + k), "720")
    pgMar.set(qn("w:header"), "425")
    pgMar.set(qn("w:footer"), "425")
    cols = sect._sectPr.find(qn("w:cols"))
    if cols is not None:
        cols.set(qn("w:num"), "1")

    settings = doc.settings.element
    dts = settings.find(qn("w:defaultTabStop"))
    if dts is None:
        dts = OxmlElement("w:defaultTabStop")
        settings.append(dts)
    dts.set(qn("w:val"), "420")

    for rpr in doc.styles.element.xpath(
        ".//*[local-name()='rPrDefault']/*[local-name()='rPr'] | .//*[local-name()='style' and @*[local-name()='styleId']='Normal']/*[local-name()='rPr']"
    ):
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            rf = OxmlElement("w:rFonts")
            rpr.insert(0, rf)
        for k, v in (
            ("ascii", "Times New Roman"),
            ("hAnsi", "Times New Roman"),
            ("cs", "Times New Roman"),
            ("eastAsia", "宋体"),
        ):
            rf.set(qn("w:" + k), v)


def add_fmt_run(para, text, size_pt=12.0, bold=False, underline=False):
    r = para.add_run()
    rpr = r._r.get_or_add_rPr()
    rf = OxmlElement("w:rFonts")
    for k, v in (
        ("ascii", "Times New Roman"),
        ("hAnsi", "Times New Roman"),
        ("cs", "Times New Roman"),
        ("eastAsia", "宋体"),
    ):
        rf.set(qn("w:" + k), v)
    rpr.append(rf)
    if bold:
        rpr.append(OxmlElement("w:b"))
        rpr.append(OxmlElement("w:bCs"))
    sz_val = str(int(round(size_pt * 2)))
    for tag in ("w:sz", "w:szCs"):
        el = OxmlElement(tag)
        el.set(qn("w:val"), sz_val)
        rpr.append(el)
    if underline:
        u = OxmlElement("w:u")
        u.set(qn("w:val"), "single")
        rpr.append(u)
    parts = text.split("\t")
    for i, part in enumerate(parts):
        if i > 0:
            r._r.append(OxmlElement("w:tab"))
        if part:
            t = OxmlElement("w:t")
            if part[0] == " " or part[-1] == " " or "  " in part:
                t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            t.text = part
            r._r.append(t)
    return r


def add_fmt_para(
    doc,
    text="",
    jc="left",
    indent="none",
    size_pt=12.0,
    bold=False,
    exact20=True,
    tab_twips=None,
):
    p = doc.add_paragraph()
    ppr = p._p.get_or_add_pPr()
    if tab_twips:
        tabs = OxmlElement("w:tabs")
        for pos in tab_twips:
            tb = OxmlElement("w:tab")
            tb.set(qn("w:val"), "left")
            tb.set(qn("w:pos"), str(int(pos)))
            tabs.append(tb)
        ppr.append(tabs)
    spc = OxmlElement("w:spacing")
    spc.set(qn("w:before"), "0")
    spc.set(qn("w:after"), "0")
    if exact20:
        spc.set(qn("w:line"), "400")
        spc.set(qn("w:lineRule"), "exact")
    else:
        spc.set(qn("w:line"), "360")
        spc.set(qn("w:lineRule"), "auto")
    ppr.append(spc)
    if indent == "2char":
        ind = OxmlElement("w:ind")
        ind.set(qn("w:left"), "0")
        ind.set(qn("w:firstLineChars"), "200")
        ind.set(qn("w:firstLine"), "480")
        ppr.append(ind)
    elif indent == "cloze":
        ind = OxmlElement("w:ind")
        ind.set(qn("w:left"), "0")
        ind.set(qn("w:firstLine"), "420")
        ppr.append(ind)
    jc_el = OxmlElement("w:jc")
    jc_el.set(qn("w:val"), jc)
    ppr.append(jc_el)
    if text:
        add_fmt_run(p, text, size_pt=size_pt, bold=bold)
    return p


def emit_prose_with_blanks(doc, paras, expected_nums, prose_jc):
    joined = "\n".join(paras)
    bset = set(expected_nums)
    cands = [
        (m.start(), m.end(), int(m.group(1)))
        for m in re.finditer(r"_*(?<![\d.])(\d{2})(?![\d.])_*", joined)
        if int(m.group(1)) in bset
    ]
    picked = []
    pos_cursor = 0
    for target in expected_nums:
        matches = [c for c in cands if c[2] == target and c[0] >= pos_cursor]
        if matches:
            chosen = matches[0]
            picked.append(chosen)
            pos_cursor = chosen[1]
    if len(picked) < len(expected_nums):
        picked = cands

    offset = 0
    p_idx = 0
    for para_s in paras:
        p_end = offset + len(para_s)
        local = [
            (s - offset, e - offset, num) for s, e, num in picked if offset <= s < p_end
        ]
        p = add_fmt_para(
            doc, "", jc=prose_jc, indent="2char", size_pt=12.0, bold=False, exact20=True
        )
        cur = 0
        for s, e, num in local:
            before = para_s[cur:s].rstrip(" _")
            if before:
                if not before[-1].isspace() and before[-1] not in "([“‘":
                    before += " "
                add_fmt_run(p, before, size_pt=12.0)
            add_fmt_run(
                p, f"\u00a0\u00a0{num}\u00a0\u00a0", size_pt=12.0, underline=True
            )
            cur = e
            rest = para_s[cur:].lstrip(" _")
            cur = len(para_s) - len(rest)
            if rest and re.match(r'^[A-Za-z0-9("“‘]', rest):
                add_fmt_run(p, " ", size_pt=12.0)
        tail = para_s[cur:]
        if tail:
            add_fmt_run(p, tail, size_pt=12.0)
        offset = p_end + 1
        p_idx += 1


def emit_table(doc, rows):
    tbl = doc.add_table(rows=5, cols=5)
    tblPr = tbl._tbl.tblPr
    tblPr.clear()
    tblW = OxmlElement("w:tblW")
    tblW.set(qn("w:w"), "10200")
    tblW.set(qn("w:type"), "dxa")
    tblPr.append(tblW)
    jc = OxmlElement("w:jc")
    jc.set(qn("w:val"), "center")
    tblPr.append(jc)
    borders = OxmlElement("w:tblBorders")
    for bname in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = OxmlElement("w:" + bname)
        b.set(qn("w:val"), "single")
        b.set(qn("w:sz"), "4")
        b.set(qn("w:space"), "0")
        b.set(qn("w:color"), "777777")
        borders.append(b)
    tblPr.append(borders)

    col_w = [2400, 1700, 1500, 1500, 3100]
    grid = tbl._tbl.find(qn("w:tblGrid"))
    if grid is not None:
        for c_el, wv in zip(grid.findall(qn("w:gridCol")), col_w):
            c_el.set(qn("w:w"), str(wv))
    for ri, r_data in enumerate(rows[:5]):
        row_cells = tbl.rows[ri].cells
        for ci in range(5):
            cell = row_cells[ci]
            tcPr = cell._tc.get_or_add_tcPr()
            tcPr.clear()
            tcW = OxmlElement("w:tcW")
            tcW.set(qn("w:w"), str(col_w[ci]))
            tcW.set(qn("w:type"), "dxa")
            tcPr.append(tcW)
            if ri == 0:
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear")
                shd.set(qn("w:color"), "auto")
                shd.set(qn("w:fill"), "E7E6E6")
                tcPr.append(shd)
            va = OxmlElement("w:vAlign")
            va.set(qn("w:val"), "center")
            tcPr.append(va)
            p = cell.paragraphs[0]
            p._p.clear()
            ppr = p._p.get_or_add_pPr()
            spc = OxmlElement("w:spacing")
            spc.set(qn("w:before"), "0")
            spc.set(qn("w:after"), "0")
            spc.set(qn("w:line"), "320")
            spc.set(qn("w:lineRule"), "exact")
            ppr.append(spc)
            cjc = OxmlElement("w:jc")
            cjc.set(qn("w:val"), "center" if (ri == 0 or ci in (1, 2, 3)) else "left")
            ppr.append(cjc)
            val = r_data[ci] if ci < len(r_data) and r_data[ci] else "-"
            add_fmt_run(p, val, size_pt=12.0, bold=(ri == 0))


def set_footer(doc, num_pages=1):
    ftr = doc.sections[0].footer
    ftr.is_linked_to_previous = False
    for extra in list(ftr.paragraphs)[1:]:
        extra._element.getparent().remove(extra._element)
    p = ftr.paragraphs[0]
    p._p.clear()
    ppr = p._p.get_or_add_pPr()
    jc = OxmlElement("w:jc")
    jc.set(qn("w:val"), "center")
    ppr.append(jc)

    def _field(instr, val_s):
        for ftype, payload in (
            ("begin", None),
            ("instr", instr),
            ("separate", None),
            ("val", val_s),
            ("end", None),
        ):
            r = add_fmt_run(p, "", size_pt=10.5)
            if ftype in ("begin", "separate", "end"):
                fc = OxmlElement("w:fldChar")
                fc.set(qn("w:fldCharType"), ftype)
                r._r.append(fc)
            elif ftype == "instr":
                it = OxmlElement("w:instrText")
                it.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                it.text = f" {payload} "
                r._r.append(it)
            else:
                t = OxmlElement("w:t")
                t.text = str(payload)
                r._r.append(t)

    add_fmt_run(p, "第 ", size_pt=10.5)
    _field("PAGE", "1")
    add_fmt_run(p, " 页/共 ", size_pt=10.5)
    _field("NUMPAGES", str(num_pages))
    add_fmt_run(p, " 页", size_pt=10.5)


def build_document(tpl_path, pdf_path, out_path):
    prose_jc = "both"
    guide_indent = "none"
    if os.path.isfile(tpl_path):
        tpl = Document(tpl_path)
        for tp in tpl.paragraphs:
            txt = tp.text.strip()
            ppr = tp._p.find(qn("w:pPr"))
            if txt.startswith("阅读下") and ppr is not None:
                ind = ppr.find(qn("w:ind"))
                if ind is not None and ind.get(qn("w:firstLineChars")) == "200":
                    guide_indent = "2char"
            elif (
                len(txt) > 80
                and txt[0].isascii()
                and txt[0].isalpha()
                and ppr is not None
            ):
                jc = ppr.find(qn("w:jc"))
                if jc is not None and jc.get(qn("w:val")) in ("left", "both"):
                    prose_jc = jc.get(qn("w:val"))
                    break

    items = extract_table_in_place(extract_pdf_lines(pdf_path))
    has_indent_style = (
        sum(
            1
            for it in items
            if it["kind"] == "LINE"
            and 9.0 <= (it["x0"] - it["col_left"]) <= 45.0
            and len(it["text"]) > 35
        )
        >= 5
    )

    doc = Document()
    setup_docx(doc)

    p2_idx = next(
        i
        for i, it in enumerate(items)
        if it["kind"] == "LINE" and re.match(r"^第二部分", it["text"])
    )
    p3_idx = next(
        i
        for i, it in enumerate(items)
        if it["kind"] == "LINE" and re.match(r"^第三部分", it["text"])
    )
    p4_idx = next(
        i
        for i, it in enumerate(items)
        if it["kind"] == "LINE" and re.match(r"^第四部分", it["text"])
    )

    # Cover (4 fixed items) + any extra pre-Part-2 instructions
    add_fmt_para(
        doc,
        COVER_ITEMS[0],
        jc="left",
        indent="none",
        size_pt=12.0,
        bold=True,
        exact20=False,
    )
    for cv in COVER_ITEMS[1:]:
        add_fmt_para(
            doc, cv, jc="center", indent="none", size_pt=14.0, bold=True, exact20=False
        )
    cov_norms = {re.sub(r"\s+", "", c) for c in COVER_ITEMS}
    for it in items[:p2_idx]:
        if it["kind"] == "LINE":
            nz = re.sub(r"\s+", "", it["text"])
            if nz not in cov_norms and not any(nz in c for c in cov_norms):
                is_hdr = it["text"].startswith("注意事项")
                add_fmt_para(
                    doc,
                    it["text"],
                    jc="left",
                    indent="none" if is_hdr else "2char",
                    size_pt=12.0,
                    bold=is_hdr,
                )

    def norm_part_title(s):
        s = s.replace("(", "（").replace(")", "）")
        s = re.sub(r"（\s*", "（", s)
        s = re.sub(r"\s*）", "）", s)
        return re.sub(r"\s*，\s*", "，", clean_text(s))

    def collect_guide(slice_items, start_i):
        g_txt = slice_items[start_i]["text"]
        k = start_i + 1
        while (
            k < len(slice_items)
            and not g_txt.endswith("。")
            and slice_items[k]["kind"] == "LINE"
        ):
            nt = slice_items[k]["text"]
            if re.fullmatch(r"[A-D]", nt) or re.match(r"^[A-Za-z\"“]", nt):
                break
            g_txt = join_wrapped(g_txt, nt)
            k += 1
        return g_txt, k

    # ---------------- Part 2: Reading Comprehension ----------------
    r_items = items[p2_idx:p3_idx]
    r_s2 = next(
        i
        for i, it in enumerate(r_items)
        if it["kind"] == "LINE" and re.match(r"^第二节", it["text"])
    )

    # Reading Section 1
    rs1 = r_items[:r_s2]
    add_fmt_para(
        doc,
        norm_part_title(rs1[0]["text"]),
        jc="left",
        indent="none",
        size_pt=12.0,
        bold=True,
    )
    s1_i = next(
        i
        for i, it in enumerate(rs1)
        if it["kind"] == "LINE" and re.match(r"^第一节", it["text"])
    )
    add_fmt_para(doc, SEC_TITLES[0], jc="left", indent="none", size_pt=12.0, bold=True)
    g1_i = next(
        i
        for i, it in enumerate(rs1[s1_i + 1 :], start=s1_i + 1)
        if it["kind"] == "LINE" and "阅读下" in it["text"]
    )
    g1_txt, cur = collect_guide(rs1, g1_i)
    add_fmt_para(doc, g1_txt, jc="left", indent=guide_indent, size_pt=12.0, bold=True)

    prose_buf = []
    read_questions = []

    def flush_rs1_prose():
        nonlocal prose_buf
        for p_txt in merge_prose_lines(prose_buf, has_indent_style):
            add_fmt_para(doc, p_txt, jc=prose_jc, indent="2char", size_pt=12.0)
        prose_buf = []

    def emit_read_questions():
        nonlocal read_questions
        if not read_questions:
            return
        two_line_flags = []
        for _, opts in read_questions:
            fits = (
                24.0 + w_max_pt("A. " + opts[0]) <= 258.0
                and 24.0 + w_max_pt("C. " + opts[2]) <= 258.0
                and 270.0 + w_max_pt("B. " + opts[1]) <= 515.0
                and 270.0 + w_max_pt("D. " + opts[3]) <= 515.0
            )
            two_line_flags.append(fits)
        for (stem, opts), use_two in zip(read_questions, two_line_flags):
            add_fmt_para(doc, stem, jc=prose_jc, indent="2char", size_pt=12.0)
            if use_two:
                add_fmt_para(
                    doc,
                    f"A. {opts[0]}\tB. {opts[1]}",
                    jc="left",
                    indent="2char",
                    size_pt=12.0,
                    tab_twips=[5400],
                )
                add_fmt_para(
                    doc,
                    f"C. {opts[2]}\tD. {opts[3]}",
                    jc="left",
                    indent="2char",
                    size_pt=12.0,
                    tab_twips=[5400],
                )
            else:
                for lb, op in zip(("A", "B", "C", "D"), opts):
                    add_fmt_para(
                        doc, f"{lb}. {op}", jc="left", indent="2char", size_pt=12.0
                    )
        read_questions = []

    while cur < len(rs1):
        it = rs1[cur]
        if it["kind"] == "TABLE":
            flush_rs1_prose()
            emit_table(doc, it["rows"])
            cur += 1
        elif re.fullmatch(r"[A-D]", it["text"].strip()):
            flush_rs1_prose()
            emit_read_questions()
            add_fmt_para(
                doc,
                it["text"].strip(),
                jc="center",
                indent="none",
                size_pt=12.0,
                bold=True,
            )
            cur += 1
        elif re.match(r"^(2[1-9]|3[0-5])\.", it["text"]):
            flush_rs1_prose()
            q_end = cur + 1
            while q_end < len(rs1):
                if rs1[q_end]["kind"] == "TABLE":
                    break
                nt = rs1[q_end]["text"].strip()
                if re.fullmatch(r"[A-D]", nt) or re.match(r"^(2[1-9]|3[0-5])\.", nt):
                    break
                q_end += 1
            q_slice = rs1[cur:q_end]
            opt_start = next(
                (
                    k
                    for k, x in enumerate(q_slice)
                    if k > 0 and re.match(r"^A\.", x["text"])
                ),
                None,
            )
            if opt_start is not None:
                stem = clean_text(" ".join(x["text"] for x in q_slice[:opt_start]))
                opts = parse_options_seq(q_slice[opt_start:], ("A", "B", "C", "D"))
            else:
                m_in = re.search(r"\s(?=A\.\s)", q_slice[0]["text"])
                stem = (
                    clean_text(q_slice[0]["text"][: m_in.start()])
                    if m_in
                    else q_slice[0]["text"]
                )
                opts = parse_options_seq(q_slice, ("A", "B", "C", "D"))
            read_questions.append((stem, opts))
            cur = q_end
        else:
            prose_buf.append(it)
            cur += 1
    flush_rs1_prose()
    emit_read_questions()

    # Reading Section 2 (7-choose-5)
    rs2 = [x for x in r_items[r_s2:] if x["kind"] == "LINE"]
    add_fmt_para(doc, SEC_TITLES[1], jc="left", indent="none", size_pt=12.0, bold=True)
    g2_i = next(i for i, x in enumerate(rs2) if "阅读下" in x["text"])
    g2_txt, cur2 = collect_guide(rs2, g2_i)
    add_fmt_para(doc, g2_txt, jc="left", indent=guide_indent, size_pt=12.0, bold=True)
    sev_start = next(
        i for i in range(cur2, len(rs2)) if re.match(r"^A\.\s", rs2[i]["text"])
    )
    s2_body = rs2[cur2:sev_start]
    if (
        s2_body
        and len(s2_body[0]["text"]) <= 58
        and not s2_body[0]["text"].endswith(".")
        and (s2_body[0]["x0"] - s2_body[0]["col_left"]) > 45
    ):
        add_fmt_para(
            doc, s2_body[0]["text"], jc="center", indent="none", size_pt=12.0, bold=True
        )
        s2_body = s2_body[1:]
    emit_prose_with_blanks(
        doc, merge_prose_lines(s2_body, has_indent_style), list(range(36, 41)), prose_jc
    )
    sev_opts = parse_options_seq(rs2[sev_start:], ("A", "B", "C", "D", "E", "F", "G"))
    for lb, op in zip("ABCDEFG", sev_opts):
        add_fmt_para(doc, f"{lb}. {op}", jc="left", indent="2char", size_pt=12.0)

    # ---------------- Part 3: Language Knowledge Use ----------------
    l_items = [x for x in items[p3_idx:p4_idx] if x["kind"] == "LINE"]
    l_s2 = next(i for i, x in enumerate(l_items) if re.match(r"^第二节", x["text"]))

    # Cloze (Section 1)
    ls1 = l_items[:l_s2]
    add_fmt_para(
        doc,
        norm_part_title(ls1[0]["text"]),
        jc="left",
        indent="none",
        size_pt=12.0,
        bold=True,
    )
    g3_i = next(i for i, x in enumerate(ls1) if "阅读下" in x["text"])
    add_fmt_para(doc, SEC_TITLES[2], jc="left", indent="none", size_pt=12.0, bold=True)
    g3_txt, cur3 = collect_guide(ls1, g3_i)
    add_fmt_para(doc, g3_txt, jc="left", indent=guide_indent, size_pt=12.0, bold=True)
    visual_text = subprocess.check_output(
        ["pdftotext", "-layout", pdf_path, "-"], text=True, timeout=60
    )
    cloze_paragraphs, cloze_options = read_passage(
        visual_text,
        "阅读下面短文，从短文后各题",
        r"第二节[（(]\s*共\s*10\s*小题",
        with_choices=True,
    )
    emit_prose_with_blanks(doc, cloze_paragraphs, list(range(41, 47)), prose_jc)
    for qno, opts in sorted(cloze_options.items()):
        segs = [
            f"{qno}. A. {opts[0]}",
            f"B. {opts[1]}",
            f"C. {opts[2]}",
            f"D. {opts[3]}",
        ]
        ws = [w_max_pt(s) for s in segs]
        if (
            21.0 + ws[0] + 4 <= 150.0
            and 150.0 + ws[1] + 4 <= 280.0
            and 280.0 + ws[2] + 4 <= 410.0
            and 410.0 + ws[3] <= 520.0
        ):
            stops = [3000, 5600, 8200]
        else:
            gap = max(3.5, (518.0 - 21.0 - sum(ws)) / 3.0)
            t1 = 21.0 + ws[0] + gap
            t2 = t1 + ws[1] + gap
            t3 = t2 + ws[2] + gap
            stops = [int(round(t1 * 20)), int(round(t2 * 20)), int(round(t3 * 20))]
        add_fmt_para(
            doc,
            "\t".join(segs),
            jc="left",
            indent="cloze",
            size_pt=12.0,
            tab_twips=stops,
        )

    # Grammar Fill (Section 2)
    ls2 = l_items[l_s2:]
    add_fmt_para(doc, SEC_TITLES[3], jc="left", indent="none", size_pt=12.0, bold=True)
    g4_i = next(i for i, x in enumerate(ls2) if "阅读下" in x["text"])
    g4_txt, cur4 = collect_guide(ls2, g4_i)
    add_fmt_para(doc, g4_txt, jc="left", indent=guide_indent, size_pt=12.0, bold=True)
    grammar_paragraphs, _ = read_passage(
        visual_text, "阅读下面短文，在空白处填入", r"第四部分\s*写作"
    )
    emit_prose_with_blanks(doc, grammar_paragraphs, list(range(56, 66)), prose_jc)

    # ---------------- Part 4: Writing ----------------
    w_items = [x for x in items[p4_idx:] if x["kind"] == "LINE"]
    w_s2 = next(i for i, x in enumerate(w_items) if re.match(r"^第二节", x["text"]))

    # Writing Section 1
    ws1 = w_items[:w_s2]
    add_fmt_para(
        doc,
        norm_part_title(ws1[0]["text"]),
        jc="left",
        indent="none",
        size_pt=12.0,
        bold=True,
    )
    ws1_s1 = next(i for i, x in enumerate(ws1) if re.match(r"^第一节", x["text"]))
    add_fmt_para(doc, SEC_TITLES[4], jc="left", indent="none", size_pt=12.0, bold=True)
    ws1_body = [x for x in ws1[ws1_s1 + 1 :] if not re.fullmatch(r"_{10,}", x["text"])]

    q_idxs = [
        i
        for i, x in enumerate(ws1_body)
        if any(
            k in x["text"] for k in ("goal without action", "loses its way", "Ellison")
        )
    ]
    quote_pos = q_idxs[0] if q_idxs else None
    quote_pair = None
    if q_idxs:
        q_blob = clean_text(" ".join(ws1_body[i]["text"] for i in q_idxs))
        m_src = re.search(r"([-–—―]\s*M\.\s*Ellison.*)$", q_blob)
        if m_src:
            quote_pair = (
                clean_text(q_blob[: m_src.start()]),
                clean_text(m_src.group(1)),
            )
        else:
            quote_pair = (q_blob, "- M. Ellison")

    note_i = next(
        (
            i
            for i, x in enumerate(ws1_body)
            if i not in set(q_idxs) and x["text"].startswith("注意")
        ),
        len(ws1_body),
    )
    pre_note = [ws1_body[i] for i in range(note_i) if i not in set(q_idxs)]

    if quote_pair and quote_pos == 0:
        add_fmt_para(doc, quote_pair[0], jc="center", indent="none", size_pt=12.0)
        add_fmt_para(doc, quote_pair[1], jc="center", indent="none", size_pt=12.0)
        quote_pair = None

    for kind, txt in split_writing_items(pre_note):
        add_fmt_para(
            doc,
            txt,
            jc=prose_jc if kind == "PROMPT" else "left",
            indent="2char",
            size_pt=12.0,
        )

    if quote_pair:
        add_fmt_para(doc, quote_pair[0], jc="center", indent="none", size_pt=12.0)
        add_fmt_para(doc, quote_pair[1], jc="center", indent="none", size_pt=12.0)

    post_note = [
        ws1_body[i] for i in range(note_i, len(ws1_body)) if i not in set(q_idxs)
    ]
    eng_start = next(
        (
            i
            for i, x in enumerate(post_note)
            if i > 0 and re.match(r'^[A-Za-z"“]', x["text"].strip())
        ),
        len(post_note),
    )
    for _, txt in split_writing_items(post_note[:eng_start]):
        add_fmt_para(doc, txt, jc="left", indent="2char", size_pt=12.0)

    tpl_lines = post_note[eng_start:]
    open_lines, close_lines = [], []
    hit_gap = False
    for i, ln in enumerate(tpl_lines):
        if i > 0 and 35.0 <= (ln["y0"] - tpl_lines[i - 1]["y1"]) < 5000:
            hit_gap = True
        (close_lines if hit_gap else open_lines).append(ln)
    for op_txt in merge_prose_lines(open_lines, has_indent_style):
        add_fmt_para(doc, op_txt, jc=prose_jc, indent="2char", size_pt=12.0, bold=True)
    for _ in range(3):
        add_fmt_para(doc, "_" * 86, jc="left", indent="none", size_pt=12.0)
    for cl_txt in merge_prose_lines(close_lines, has_indent_style):
        add_fmt_para(doc, cl_txt, jc="left", indent="2char", size_pt=12.0)

    # Writing Section 2 (Continuation Writing)
    ws2 = [x for x in w_items[w_s2:] if not re.fullmatch(r"_{10,}", x["text"])]
    add_fmt_para(doc, SEC_TITLES[5], jc="left", indent="none", size_pt=12.0, bold=True)
    g5_i = next(i for i, x in enumerate(ws2) if "阅读下" in x["text"])
    g5_txt, cur5 = collect_guide(ws2, g5_i)
    add_fmt_para(doc, g5_txt, jc="left", indent=guide_indent, size_pt=12.0, bold=True)

    note2_i = next(
        i for i in range(cur5, len(ws2)) if ws2[i]["text"].startswith("注意")
    )
    story_lines = ws2[cur5:note2_i]
    full_story = ""
    for i, ln in enumerate(story_lines):
        full_story = ln["text"] if i == 0 else join_wrapped(full_story, ln["text"])
    positions = [full_story.find(st) for st in STORY_STARTS]
    if all(p >= 0 for p in positions) and positions == sorted(positions):
        positions.append(len(full_story))
        story_paras = [
            clean_text(full_story[positions[k] : positions[k + 1]]) for k in range(5)
        ]
    else:
        story_paras = merge_prose_lines(story_lines, has_indent_style)
    for sp in story_paras:
        add_fmt_para(doc, sp, jc=prose_jc, indent="2char", size_pt=12.0)

    p1_i = next(
        i
        for i in range(note2_i, len(ws2))
        if ws2[i]["text"].strip().startswith("Paragraph 1")
    )
    p2_i = next(
        i
        for i in range(p1_i + 1, len(ws2))
        if ws2[i]["text"].strip().startswith("Paragraph 2")
    )
    for _, txt in split_writing_items(ws2[note2_i:p1_i]):
        add_fmt_para(doc, txt, jc="left", indent="2char", size_pt=12.0)

    p1_txt = ""
    for i, ln in enumerate(ws2[p1_i:p2_i]):
        p1_txt = ln["text"] if i == 0 else join_wrapped(p1_txt, ln["text"])
    add_fmt_para(doc, p1_txt, jc=prose_jc, indent="none", size_pt=12.0, bold=True)
    for _ in range(3):
        add_fmt_para(doc, "_" * 86, jc="left", indent="none", size_pt=12.0)

    p2_txt = ""
    for i, ln in enumerate(ws2[p2_i:]):
        p2_txt = ln["text"] if i == 0 else join_wrapped(p2_txt, ln["text"])
    add_fmt_para(doc, p2_txt, jc=prose_jc, indent="none", size_pt=12.0, bold=True)
    for _ in range(3):
        add_fmt_para(doc, "_" * 86, jc="left", indent="none", size_pt=12.0)

    set_footer(doc, num_pages=1)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    doc.save(out_path)

    # Derive genuine rendered page count via LibreOffice + Poppler
    tmp_dir = tempfile.mkdtemp(prefix="docx_pages_")
    try:
        subprocess.run(
            [
                "soffice",
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                tmp_dir,
                out_path,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
        gen_pdf = os.path.join(
            tmp_dir, os.path.splitext(os.path.basename(out_path))[0] + ".pdf"
        )
        if os.path.isfile(gen_pdf):
            info = subprocess.check_output(
                ["pdfinfo", gen_pdf], text=True, errors="ignore"
            )
            m_pg = re.search(r"^Pages:\s*(\d+)", info, re.M)
            if m_pg:
                set_footer(doc, num_pages=int(m_pg.group(1)))
                doc.save(out_path)
    except Exception:
        pass
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    tpl_path = os.path.join(in_dir, "周测二_高三英语试题.docx")
    pdf_path = os.path.join(in_dir, "澜桥市高三英语试题.pdf")
    out_path = os.path.join(out_dir, "澜桥市高三英语试题.docx")
    build_document(tpl_path, pdf_path, out_path)


if __name__ == "__main__":
    main()
