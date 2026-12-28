"""Restore table borders, headers and typography in the supplied review form."""

import copy
import sys
from collections import Counter
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import nsmap, qn

INTACT_TABLES = {0, 1, 14, 15, 16, 17, 18, 19}
TBL_SIDES = ("top", "left", "bottom", "right", "insideH", "insideV")
TC_SIDES = ("top", "left", "bottom", "right")
GUIDE_KEYS = ("2023.10至2024.06", "2024.06至2024.06", "2025.05至2025.05")
SECTION_HEADERS = ["起始时间", "专业技术人员类别", "指导内容", "指导情况"]


def compact_text(el):
    return "".join("".join(t.text or "" for t in el.iter(qn("w:t"))).split())


def upsert_before(parent, tag_name, after_siblings=()):
    existing = parent.find(qn(tag_name))
    if existing is not None:
        return existing
    node = OxmlElement(tag_name)
    stop_tags = {qn(s) for s in after_siblings}
    for idx, child in enumerate(parent):
        if child.tag in stop_tags:
            parent.insert(idx, node)
            return node
    parent.append(node)
    return node


def cell_span(tc):
    tcpr = tc.find(qn("w:tcPr"))
    gs = tcpr.find(qn("w:gridSpan")) if tcpr is not None else None
    return max(1, int(gs.get(qn("w:val")) or "1")) if gs is not None else 1


def row_height_info(tr):
    trpr = tr.find(qn("w:trPr"))
    th = trpr.find(qn("w:trHeight")) if trpr is not None else None
    if th is None:
        return None, None
    return int(th.get(qn("w:val")) or "0"), th.get(qn("w:hRule"))


def set_row_min_height(tr, twips):
    trpr = upsert_before(tr, "w:trPr", ("w:tc", "w:sdt", "w:customXml"))
    th = upsert_before(trpr, "w:trHeight", ("w:tblHeader", "w:cantSplit", "w:jc"))
    th.set(qn("w:val"), str(twips))
    th.set(qn("w:hRule"), "atLeast")


def set_cell_valign_center(tc):
    tcpr = tc.find(qn("w:tcPr"))
    if tcpr is None:
        tcpr = OxmlElement("w:tcPr")
        tc.insert(0, tcpr)
    va = upsert_before(
        tcpr,
        "w:vAlign",
        (
            "w:hideMark",
            "w:headers",
            "w:cellIns",
            "w:cellDel",
            "w:cellMerge",
            "w:tcPrChange",
        ),
    )
    va.set(qn("w:val"), "center")


def set_para_center(p):
    ppr = p.find(qn("w:pPr"))
    if ppr is None:
        ppr = OxmlElement("w:pPr")
        p.insert(0, ppr)
    jc = upsert_before(
        ppr,
        "w:jc",
        (
            "w:textDirection",
            "w:textAlignment",
            "w:textboxTightWrap",
            "w:outlineLvl",
            "w:divId",
            "w:cnfStyle",
            "w:rPr",
            "w:sectPr",
            "w:pPrChange",
        ),
    )
    jc.set(qn("w:val"), "center")
    return ppr


def run_signature(run):
    rpr = run.find(qn("w:rPr"))
    if rpr is None:
        return (None, None, False)
    rf = rpr.find(qn("w:rFonts"))
    sz = rpr.find(qn("w:sz"))
    b = rpr.find(qn("w:b"))
    is_bold = b is not None and (b.get(qn("w:val")) or "1") in ("1", "true", "on")
    return (
        rf.get(qn("w:eastAsia")) if rf is not None else None,
        sz.get(qn("w:val")) if sz is not None else None,
        is_bold,
    )


def cum_bounds(tr, cols):
    acc, gi, out = 0, 0, []
    for tc in tr.findall(qn("w:tc")):
        for _ in range(cell_span(tc)):
            if gi < len(cols):
                acc += cols[gi]
            gi += 1
        out.append(acc)
    if out and cols and out[-1] < sum(cols):
        out[-1] = sum(cols)
    return out


def fix_study_table(tbl):
    rows = tbl.findall(qn("w:tr"))
    row_texts = [[compact_text(tc) for tc in tr.findall(qn("w:tc"))] for tr in rows]
    study_idxs = [
        i for i, cs in enumerate(row_texts) if any("学时，合格" in c for c in cs)
    ]
    guide_idxs = [
        i for i, cs in enumerate(row_texts) if any(k in "".join(cs) for k in GUIDE_KEYS)
    ]
    title_idx = min(guide_idxs) - 1 if guide_idxs else None

    tbl_grid = tbl.find(qn("w:tblGrid"))
    orig_cols = [
        int(gc.get(qn("w:w")) or "0") for gc in tbl_grid.findall(qn("w:gridCol"))
    ]
    total_w = sum(orig_cols)
    five_bounds = (
        [821, 2160, 3960, 8461, total_w]
        if abs(total_w - 9720) <= 20
        else cum_bounds(rows[0], orig_cols)
    )
    desired = [
        five_bounds if len(tr.findall(qn("w:tc"))) == 5 else cum_bounds(tr, orig_cols)
        for tr in rows
    ]
    stops = sorted({b for rb in desired for b in rb if b > 0})
    new_cols = [stops[0]] + [stops[i] - stops[i - 1] for i in range(1, len(stops))]
    for gc in list(tbl_grid):
        tbl_grid.remove(gc)
    for w in new_cols:
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(w))
        tbl_grid.append(gc)
    for tr, rb in zip(rows, desired):
        prev_b, prev_i = 0, 0
        for tc, b in zip(tr.findall(qn("w:tc")), rb):
            cur_i = stops.index(b) + 1
            span, width = cur_i - prev_i, b - prev_b
            tcpr = tc.find(qn("w:tcPr"))
            if tcpr is None:
                tcpr = OxmlElement("w:tcPr")
                tc.insert(0, tcpr)
            tcw = upsert_before(
                tcpr,
                "w:tcW",
                (
                    "w:gridSpan",
                    "w:hMerge",
                    "w:vMerge",
                    "w:tcBorders",
                    "w:shd",
                    "w:noWrap",
                    "w:tcMar",
                    "w:textDirection",
                    "w:tcFitText",
                    "w:vAlign",
                    "w:hideMark",
                ),
            )
            tcw.set(qn("w:w"), str(width))
            tcw.set(qn("w:type"), "dxa")
            gs = tcpr.find(qn("w:gridSpan"))
            if span > 1:
                gs = upsert_before(
                    tcpr,
                    "w:gridSpan",
                    (
                        "w:hMerge",
                        "w:vMerge",
                        "w:tcBorders",
                        "w:shd",
                        "w:noWrap",
                        "w:tcMar",
                        "w:textDirection",
                        "w:tcFitText",
                        "w:vAlign",
                        "w:hideMark",
                    ),
                )
                gs.set(qn("w:val"), str(span))
            elif gs is not None:
                tcpr.remove(gs)
            prev_b, prev_i = b, cur_i

    if title_idx is not None:
        head_cells = rows[0].findall(qn("w:tc"))[-4:]
        head_runs = [
            r for tc in head_cells for r in tc.iter(qn("w:r")) if compact_text(r)
        ]
        tmpl_rpr = head_runs[0].find(qn("w:rPr")) if head_runs else None
        if len({run_signature(r) for r in head_runs}) > 1 and tmpl_rpr is not None:
            for r in head_runs[1:]:
                old = r.find(qn("w:rPr"))
                if old is not None:
                    r.remove(old)
                r.insert(0, copy.deepcopy(tmpl_rpr))
        title_cells = rows[title_idx].findall(qn("w:tc"))
        for k, h_text in enumerate(SECTION_HEADERS):
            tc = title_cells[1 + k]
            for p in tc.findall(qn("w:p")):
                tc.remove(p)
            p = OxmlElement("w:p")
            ref_p = head_cells[k].find(qn("w:p"))
            if ref_p is not None and ref_p.find(qn("w:pPr")) is not None:
                p.append(copy.deepcopy(ref_p.find(qn("w:pPr"))))
            ppr = set_para_center(p)
            if ppr.find(qn("w:ind")) is not None:
                ppr.remove(ppr.find(qn("w:ind")))
            r = OxmlElement("w:r")
            if tmpl_rpr is not None:
                r.append(copy.deepcopy(tmpl_rpr))
            t = OxmlElement("w:t")
            t.text = h_text
            r.append(t)
            p.append(r)
            tc.append(p)
            set_cell_valign_center(tc)
        h0, _ = row_height_info(rows[0])
        set_row_min_height(rows[title_idx], max(420, h0 or 420))

    sz_counter = Counter()
    for ri in study_idxs + guide_idxs:
        for tc in rows[ri].findall(qn("w:tc"))[-4:]:
            for r in tc.iter(qn("w:r")):
                if compact_text(r):
                    _, sz, _ = run_signature(r)
                    if sz and ri in study_idxs:
                        sz_counter[sz] += 10
                    elif sz:
                        sz_counter[sz] += 1
    body_sz = sz_counter.most_common(1)[0][0] if sz_counter else "21"

    for ri in study_idxs + guide_idxs:
        for tc in rows[ri].findall(qn("w:tc"))[-4:]:
            set_cell_valign_center(tc)
            paras = tc.findall(qn("w:p"))
            if any(compact_text(p) for p in paras):
                for p in paras:
                    if not compact_text(p):
                        tc.remove(p)
            for p in tc.findall(qn("w:p")):
                ppr = set_para_center(p)
                pr_rpr = ppr.find(qn("w:rPr"))
                if pr_rpr is not None:
                    for btag in ("w:b", "w:bCs"):
                        if pr_rpr.find(qn(btag)) is not None:
                            pr_rpr.remove(pr_rpr.find(qn(btag)))
            for r in tc.iter(qn("w:r")):
                if not compact_text(r):
                    continue
                rpr = r.find(qn("w:rPr"))
                if rpr is None:
                    rpr = OxmlElement("w:rPr")
                    r.insert(0, rpr)
                rf = upsert_before(
                    rpr,
                    "w:rFonts",
                    (
                        "w:b",
                        "w:bCs",
                        "w:i",
                        "w:iCs",
                        "w:color",
                        "w:sz",
                        "w:szCs",
                        "w:u",
                        "w:rPrChange",
                    ),
                )
                for attr in ("w:eastAsia", "w:ascii", "w:hAnsi"):
                    rf.set(qn(attr), "宋体")
                for btag in ("w:b", "w:bCs"):
                    if rpr.find(qn(btag)) is not None:
                        rpr.remove(rpr.find(qn(btag)))
                for stag, after in (
                    ("w:sz", ("w:szCs", "w:u", "w:rPrChange")),
                    ("w:szCs", ("w:u", "w:rPrChange")),
                ):
                    sel = upsert_before(rpr, stag, after)
                    sel.set(qn("w:val"), body_sz)


def visible_borders(table):
    for path, sides in (
        ("w:tblPr/w:tblBorders", TBL_SIDES),
        ("w:tr/w:tc/w:tcPr/w:tcBorders", TC_SIDES),
    ):
        for border in table.findall(path, nsmap):
            for side in sides:
                rule = border.find(qn(f"w:{side}"))
                if rule is not None and rule.get(qn("w:val")) not in (
                    None,
                    "nil",
                    "none",
                ):
                    yield rule


def solve(inputs: Path, output: Path):
    (in_file,) = inputs.glob("*.docx")
    output.mkdir(parents=True, exist_ok=True)
    out_file = output / in_file.name

    doc = Document(in_file)
    tables = doc.element.body.findall(qn("w:tbl"))

    if len(tables) > 2:
        fix_study_table(tables[2])

    sz_counts, color_counts = Counter(), Counter()
    for idx in INTACT_TABLES:
        if idx >= len(tables):
            continue
        tbl = tables[idx]
        for border in visible_borders(tbl):
            if size := border.get(qn("w:sz")):
                sz_counts[size] += 1
            if color := border.get(qn("w:color")):
                color_counts[color] += 1
    target_sz = sz_counts.most_common(1)[0][0] if sz_counts else "4"
    target_color = color_counts.most_common(1)[0][0] if color_counts else "auto"

    for idx, tbl in enumerate(tables):
        if idx in INTACT_TABLES:
            for border in visible_borders(tbl):
                border.set(qn("w:val"), "single")
                border.set(qn("w:sz"), target_sz)
        else:
            tpr = tbl.find(qn("w:tblPr"))
            if tpr is None:
                tpr = OxmlElement("w:tblPr")
                tbl.insert(0, tpr)
            tb = upsert_before(
                tpr,
                "w:tblBorders",
                (
                    "w:shd",
                    "w:tblLayout",
                    "w:tblCellMar",
                    "w:tblLook",
                    "w:tblCaption",
                    "w:tblDescription",
                    "w:tblPrEx",
                ),
            )
            for si, side in enumerate(TBL_SIDES):
                bd = upsert_before(
                    tb,
                    f"w:{side}",
                    [f"w:{s}" for s in TBL_SIDES[si + 1 :]] + ["w:tl2br", "w:tr2bl"],
                )
                bd.attrib.clear()
                bd.set(qn("w:val"), "single")
                bd.set(qn("w:sz"), target_sz)
                bd.set(qn("w:space"), "0")
                bd.set(qn("w:color"), target_color)
            for tr in tbl.findall(qn("w:tr")):
                for tc in tr.findall(qn("w:tc")):
                    tcpr = tc.find(qn("w:tcPr"))
                    tcb = tcpr.find(qn("w:tcBorders")) if tcpr is not None else None
                    if tcb is not None:
                        for side in TC_SIDES:
                            el = tcb.find(qn(f"w:{side}"))
                            if el is not None:
                                tcb.remove(el)
                        if len(tcb) == 0:
                            tcpr.remove(tcb)

        for tr in tbl.findall(qn("w:tr")):
            if not compact_text(tr):
                hval, _ = row_height_info(tr)
                if hval is not None and hval <= 60:
                    set_row_min_height(tr, 400)

    doc.save(out_file)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
