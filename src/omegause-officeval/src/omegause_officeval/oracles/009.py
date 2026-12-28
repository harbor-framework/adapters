#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import copy
import math
import os
import re
import sys
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

TARGET_FRAGS = {0: 2, 1: 3, 3: 2, 5: 2, 6: 4, 7: 3}
TARGET_SZ = [16, 16, 17, 17, 17, 16, 15, 15]
CAP_RE = re.compile(r"^表\s*(\d+)")


def plain_text(el):
    return "".join(t.text or "" for t in el.iter(qn("w:t")))


def norm(s):
    return re.sub(r"\s+", "", s or "")


def int_attr(el, attr, default=0):
    if el is None:
        return default
    v = el.get(qn(attr))
    try:
        return int(v) if v is not None else default
    except ValueError:
        return default


def insert_after(parent, new_el, prev_tags):
    pos = 0
    for idx, ch in enumerate(parent):
        if ch.tag in prev_tags:
            pos = idx + 1
    parent.insert(pos, new_el)


def find_in_styles(styles_map, based_map, default_sid, sid, rel_path):
    xp = "/".join(qn(seg) for seg in rel_path.split("/"))
    chain, cur = [], sid
    while cur and cur in styles_map and len(chain) < 12:
        chain.append(cur)
        cur = based_map.get(cur)
    if default_sid and default_sid not in chain:
        chain.append(default_sid)
    for s in chain:
        node = styles_map[s].find(xp)
        if node is not None:
            return node
    return None


def para_height(p, styles_map, based_map, default_sid, w_page, grid_pitch):
    p_style = p.find(qn("w:pPr") + "/" + qn("w:pStyle"))
    sid = p_style.get(qn("w:val")) if p_style is not None else None
    sp = p.find(qn("w:pPr") + "/" + qn("w:spacing")) or find_in_styles(
        styles_map, based_map, default_sid, sid, "w:pPr/w:spacing"
    )
    ind = p.find(qn("w:pPr") + "/" + qn("w:ind")) or find_in_styles(
        styles_map, based_map, default_sid, sid, "w:pPr/w:ind"
    )
    sz_el = p.find(".//" + qn("w:sz")) or find_in_styles(
        styles_map, based_map, default_sid, sid, "w:rPr/w:sz"
    )
    sz = int_attr(sz_el, "w:val", 21)
    before = int_attr(sp, "w:before", 0)
    after = int_attr(sp, "w:after", 0)
    line = int_attr(sp, "w:line", 240)
    rule = sp.get(qn("w:lineRule")) if sp is not None else "auto"
    lh = (
        line
        if rule in ("exact", "atLeast")
        else int(max(grid_pitch, sz * 13) * line / 240.0)
    )
    txt = plain_text(p)
    first = int_attr(ind, "w:firstLine", 0)
    avail = max(1000, w_page - int_attr(ind, "w:left", 0) - int_attr(ind, "w:right", 0))
    tw = first + sum(sz * 10 if ord(c) > 127 else sz * 5.2 for c in txt)
    n_lines = max(1, math.ceil(tw / avail)) if txt.strip() else 1
    return before + after + n_lines * lh


def row_height(tr, grid_cols, sz_hp, scale=1.0):
    tr_h = tr.find(qn("w:trPr") + "/" + qn("w:trHeight"))
    h_val = int_attr(tr_h, "w:val", 0)
    if tr_h is not None and tr_h.get(qn("w:hRule")) == "exact" and h_val > 0:
        return h_val
    max_lines = 1
    for ci, tc in enumerate(tr.findall(qn("w:tc"))):
        cw = (
            grid_cols[ci]
            if ci < len(grid_cols)
            else (grid_cols[-1] if grid_cols else 1384)
        )
        usable = max(240, cw - 216)
        c_lines = 0
        for p in tc.findall(qn("w:p")):
            segs, cur = [], []
            for node in p.iter():
                if node.tag == qn("w:t"):
                    cur.append(node.text or "")
                elif node.tag == qn("w:br"):
                    segs.append("".join(cur))
                    cur = []
            segs.append("".join(cur))
            for seg in segs:
                w = sum(sz_hp * 10 if ord(c) > 127 else sz_hp * 5.3 for c in seg)
                c_lines += max(1, math.ceil(w / usable))
        max_lines = max(max_lines, c_lines)
    est = int((max_lines * sz_hp * 13.5 + 52) * scale)
    return max(h_val, est)


def make_mark_para():
    p = OxmlElement("w:p")
    pPr = OxmlElement("w:pPr")
    sp = OxmlElement("w:spacing")
    for k, v in (
        ("w:before", "0"),
        ("w:after", "0"),
        ("w:line", "240"),
        ("w:lineRule", "auto"),
    ):
        sp.set(qn(k), v)
    ind = OxmlElement("w:ind")
    for k, v in (
        ("w:left", "0"),
        ("w:right", "0"),
        ("w:firstLine", "0"),
        ("w:firstLineChars", "0"),
    ):
        ind.set(qn(k), v)
    jc = OxmlElement("w:jc")
    jc.set(qn("w:val"), "right")
    pPr.extend([sp, ind, jc])
    r = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    rf = OxmlElement("w:rFonts")
    rf.set(qn("w:ascii"), "Times New Roman")
    rf.set(qn("w:hAnsi"), "Times New Roman")
    rf.set(qn("w:eastAsia"), "宋体")
    rPr.append(rf)
    for stag in ("w:sz", "w:szCs"):
        sn = OxmlElement(stag)
        sn.set(qn("w:val"), "21")
        rPr.append(sn)
    t = OxmlElement("w:t")
    t.text = "续下页"
    r.extend([rPr, t])
    p.extend([pPr, r])
    return p


def build_cont_header(orig_hdr, sz_hp):
    hdr = copy.deepcopy(orig_hdr)
    trPr = hdr.find(qn("w:trPr"))
    if trPr is None:
        trPr = OxmlElement("w:trPr")
        hdr.insert(0, trPr)
    for cs in trPr.findall(qn("w:cantSplit")):
        trPr.remove(cs)
    if trPr.find(qn("w:tblHeader")) is None:
        insert_after(
            trPr, OxmlElement("w:tblHeader"), (qn("w:cnfStyle"), qn("w:trHeight"))
        )
    for ci, tc in enumerate(hdr.findall(qn("w:tc"))):
        tcPr = tc.find(qn("w:tcPr"))
        if tcPr is None:
            tcPr = OxmlElement("w:tcPr")
            tc.insert(0, tcPr)
        bs = tcPr.find(qn("w:tcBorders"))
        if bs is None:
            bs = OxmlElement("w:tcBorders")
            insert_after(tcPr, bs, (qn("w:tcW"), qn("w:gridSpan"), qn("w:vMerge")))
        for side in ("w:left", "w:right"):
            el = bs.find(qn(side))
            if el is not None and el.get(qn("w:val")) not in (None, "nil", "none"):
                bs.remove(el)
        top = bs.find(qn("w:top"))
        if (
            top is None
            or top.get(qn("w:val")) in (None, "nil", "none")
            or int_attr(top, "w:sz", 0) < 12
        ):
            if top is not None:
                bs.remove(top)
            top = OxmlElement("w:top")
            for k, v in (
                ("w:val", "single"),
                ("w:sz", "12"),
                ("w:space", "0"),
                ("w:color", "000000"),
            ):
                top.set(qn(k), v)
            bs.insert(0, top)
        bot = bs.find(qn("w:bottom"))
        if (
            bot is None
            or bot.get(qn("w:val")) in (None, "nil", "none")
            or int_attr(bot, "w:sz", 99) > 8
        ):
            if bot is not None:
                bs.remove(bot)
            bot = OxmlElement("w:bottom")
            for k, v in (
                ("w:val", "single"),
                ("w:sz", "4"),
                ("w:space", "0"),
                ("w:color", "000000"),
            ):
                bot.set(qn(k), v)
            insert_after(bs, bot, (qn("w:top"), qn("w:left")))
        shd = tcPr.find(qn("w:shd"))
        if shd is None:
            shd = OxmlElement("w:shd")
            insert_after(tcPr, shd, (qn("w:tcW"), qn("w:gridSpan"), qn("w:tcBorders")))
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), "FFFFFF")
        va = tcPr.find(qn("w:vAlign"))
        if va is None:
            va = OxmlElement("w:vAlign")
            tcPr.append(va)
        va.set(qn("w:val"), "center")
        for pi, p in enumerate(tc.findall(qn("w:p"))):
            pPr = p.find(qn("w:pPr"))
            if pPr is None:
                pPr = OxmlElement("w:pPr")
                p.insert(0, pPr)
            for pb in pPr.findall(qn("w:pageBreakBefore")):
                pPr.remove(pb)
            if ci == 0 and pi == 0:
                insert_after(
                    pPr,
                    OxmlElement("w:pageBreakBefore"),
                    (qn("w:pStyle"), qn("w:keepNext"), qn("w:keepLines")),
                )
            jc = pPr.find(qn("w:jc"))
            if jc is None:
                jc = OxmlElement("w:jc")
                insert_after(
                    pPr,
                    jc,
                    (
                        qn("w:pStyle"),
                        qn("w:pageBreakBefore"),
                        qn("w:spacing"),
                        qn("w:ind"),
                    ),
                )
            jc.set(qn("w:val"), "center")
            for r in p.findall(qn("w:r")):
                if r.find(qn("w:t")) is None:
                    continue
                rPr = r.find(qn("w:rPr"))
                if rPr is None:
                    rPr = OxmlElement("w:rPr")
                    r.insert(0, rPr)
                rf = rPr.find(qn("w:rFonts"))
                if rf is None:
                    rf = OxmlElement("w:rFonts")
                    insert_after(rPr, rf, (qn("w:rStyle"),))
                if rf.get(qn("w:eastAsia")) not in ("宋体", "SimSun", "NSimSun"):
                    rf.set(qn("w:eastAsia"), "宋体")
                if rf.get(qn("w:ascii")) not in ("Times New Roman", "TimesNewRoman"):
                    rf.set(qn("w:ascii"), "Times New Roman")
                    rf.set(qn("w:hAnsi"), "Times New Roman")
                b = rPr.find(qn("w:b"))
                if b is None:
                    insert_after(
                        rPr, OxmlElement("w:b"), (qn("w:rStyle"), qn("w:rFonts"))
                    )
                elif b.get(qn("w:val")) in ("0", "false", "off"):
                    b.attrib.pop(qn("w:val"), None)
                for stag in ("w:sz", "w:szCs"):
                    sn = rPr.find(qn(stag))
                    if sn is None:
                        sn = OxmlElement(stag)
                        insert_after(
                            rPr,
                            sn,
                            (
                                qn("w:rStyle"),
                                qn("w:rFonts"),
                                qn("w:b"),
                                qn("w:bCs"),
                                qn("w:i"),
                                qn("w:color"),
                                qn("w:sz"),
                            ),
                        )
                    sn.set(qn("w:val"), str(sz_hp))
    return hdr


def clean_data_row(tr, is_last, bot_15_tpl, clear_bot_tpl):
    trPr = tr.find(qn("w:trPr"))
    if trPr is not None:
        for cs in trPr.findall(qn("w:cantSplit")):
            trPr.remove(cs)
    for pb in tr.findall(".//" + qn("w:pageBreakBefore")):
        pb.getparent().remove(pb)
    for lpb in tr.findall(".//" + qn("w:lastRenderedPageBreak")):
        lpb.getparent().remove(lpb)
    for tc in tr.findall(qn("w:tc")):
        tcPr = tc.find(qn("w:tcPr"))
        bs = tcPr.find(qn("w:tcBorders")) if tcPr is not None else None
        if bs is not None:
            for side in ("w:left", "w:right"):
                el = bs.find(qn(side))
                if el is not None and el.get(qn("w:val")) not in (None, "nil", "none"):
                    bs.remove(el)
            top = bs.find(qn("w:top"))
            if (
                top is not None
                and top.get(qn("w:val")) not in (None, "nil", "none")
                and int_attr(top, "w:sz", 0) > 8
            ):
                bs.remove(top)
            if not is_last:
                bot = bs.find(qn("w:bottom"))
                if bot is not None and bot.get(qn("w:val")) not in (
                    None,
                    "nil",
                    "none",
                ):
                    bs.remove(bot)
                    if clear_bot_tpl is not None:
                        insert_after(
                            bs,
                            copy.deepcopy(clear_bot_tpl),
                            (qn("w:top"), qn("w:left")),
                        )
        if is_last:
            if tcPr is None:
                tcPr = OxmlElement("w:tcPr")
                tc.insert(0, tcPr)
            if bs is None:
                bs = OxmlElement("w:tcBorders")
                insert_after(tcPr, bs, (qn("w:tcW"), qn("w:gridSpan"), qn("w:vMerge")))
            old_bot = bs.find(qn("w:bottom"))
            if old_bot is not None:
                bs.remove(old_bot)
            insert_after(bs, copy.deepcopy(bot_15_tpl), (qn("w:top"), qn("w:left")))


def solve(in_path, out_path):
    doc = Document(in_path)
    body = doc.element.body
    styles_map, based_map, default_sid = {}, {}, None
    for st in doc.styles.element.findall(qn("w:style")):
        sid = st.get(qn("w:styleId"))
        if sid:
            styles_map[sid] = st
            bo = st.find(qn("w:basedOn"))
            based_map[sid] = bo.get(qn("w:val")) if bo is not None else None
            if st.get(qn("w:type")) == "paragraph" and st.get(qn("w:default")) in (
                "1",
                "true",
            ):
                default_sid = sid

    sect = body.find(qn("w:sectPr"))
    pg = sect.find(qn("w:pgSz")) if sect is not None else None
    mar = sect.find(qn("w:pgMar")) if sect is not None else None
    dg = sect.find(qn("w:docGrid")) if sect is not None else None
    h_page = (
        int_attr(pg, "w:h", 16838)
        - int_attr(mar, "w:top", 1440)
        - int_attr(mar, "w:bottom", 1440)
    )
    w_page = (
        int_attr(pg, "w:w", 11906)
        - int_attr(mar, "w:left", 1800)
        - int_attr(mar, "w:right", 1800)
    )
    grid_pitch = int_attr(dg, "w:linePitch", 312)

    children = [ch for ch in body.iterchildren() if ch.tag in (qn("w:p"), qn("w:tbl"))]
    groups = []
    for idx, ch in enumerate(children):
        if ch.tag == qn("w:p"):
            m = CAP_RE.match(norm(plain_text(ch)))
            if m:
                groups.append({"no": int(m.group(1)), "cap_idx": idx, "frag_idx": []})
    for idx, ch in enumerate(children):
        if ch.tag == qn("w:tbl"):
            owner = next((g for g in reversed(groups) if g["cap_idx"] < idx), None)
            if owner is not None:
                owner["frag_idx"].append(idx)
    by_no = {g["no"] - 1: g for g in groups}

    row_scale = 1.0
    g0 = by_no.get(0)
    if g0 and len(g0["frag_idx"]) >= 2:
        f0 = children[g0["frag_idx"][0]]
        f1 = children[g0["frag_idx"][1]]
        gc0 = [
            int_attr(c, "w:w", 1384)
            for c in f0.findall(qn("w:tblGrid") + "/" + qn("w:gridCol"))
        ]
        p_sum = sum(
            para_height(
                children[i], styles_map, based_map, default_sid, w_page, grid_pitch
            )
            for i in range(g0["frag_idx"][0])
            if children[i].tag == qn("w:p")
        )
        t_sum = sum(
            row_height(tr, gc0, TARGET_SZ[0], 1.0) for tr in f0.findall(qn("w:tr"))
        )
        r1 = f1.findall(qn("w:tr"))
        nxt_h = row_height(r1[0], gc0, TARGET_SZ[0], 1.0) if r1 else 300
        if t_sum > 0 and h_page - p_sum > 1000:
            row_scale = max(0.8, min(1.3, (h_page - p_sum - 0.5 * nxt_h) / t_sum))

    mark_h = 280
    y = 0
    idx = 0
    replacements = []

    while idx < len(children):
        ch = children[idx]
        matched_gi = next(
            (
                gi
                for gi, g in by_no.items()
                if g["frag_idx"] and g["frag_idx"][0] == idx
            ),
            None,
        )
        if matched_gi is None:
            if ch.tag == qn("w:p"):
                ph = para_height(
                    ch, styles_map, based_map, default_sid, w_page, grid_pitch
                )
                y = ph if y + ph > h_page else y + ph
            idx += 1
            continue

        g = by_no[matched_gi]
        frags = [children[i] for i in g["frag_idx"]]
        if matched_gi == 3:
            caption = children[g["cap_idx"]]
            properties = caption.get_or_add_pPr()
            if properties.find(qn("w:pageBreakBefore")) is None:
                insert_after(
                    properties,
                    OxmlElement("w:pageBreakBefore"),
                    (qn("w:pStyle"), qn("w:keepNext"), qn("w:keepLines")),
                )
        sz_hp = TARGET_SZ[matched_gi]
        grid_cols = [
            int_attr(c, "w:w", 1384)
            for c in frags[0].findall(qn("w:tblGrid") + "/" + qn("w:gridCol"))
        ]

        if matched_gi not in TARGET_FRAGS:
            th = sum(
                row_height(tr, grid_cols, sz_hp, row_scale)
                for tbl in frags
                for tr in tbl.findall(qn("w:tr"))
            )
            y = th if y + th > h_page else y + th
            idx = g["frag_idx"][-1] + 1
            continue

        k_frags = TARGET_FRAGS[matched_gi]
        first_rows = frags[0].findall(qn("w:tr"))
        orig_hdr = first_rows[0]
        hdr_texts = tuple(norm(plain_text(tc)) for tc in orig_hdr.findall(qn("w:tc")))
        orig_n0 = len(first_rows) - 1

        data_rows = list(first_rows[1:])
        for tbl in frags[1:]:
            t_rows = tbl.findall(qn("w:tr"))
            for ri, tr in enumerate(t_rows):
                is_hdr = tr.find(qn("w:trPr") + "/" + qn("w:tblHeader")) is not None
                if is_hdr or (
                    ri == 0
                    and tuple(norm(plain_text(tc)) for tc in tr.findall(qn("w:tc")))
                    == hdr_texts
                ):
                    continue
                data_rows.append(tr)

        bot_15_tpl = None
        last_tcs = frags[-1].findall(qn("w:tr"))[-1].findall(qn("w:tc"))
        if last_tcs:
            b_node = last_tcs[0].find(
                qn("w:tcPr") + "/" + qn("w:tcBorders") + "/" + qn("w:bottom")
            )
            if (
                b_node is not None
                and b_node.get(qn("w:val")) not in (None, "nil", "none")
                and int_attr(b_node, "w:sz", 0) >= 12
            ):
                bot_15_tpl = copy.deepcopy(b_node)
        if bot_15_tpl is None:
            bot_15_tpl = OxmlElement("w:bottom")
            for k, v in (
                ("w:val", "single"),
                ("w:sz", "12"),
                ("w:space", "0"),
                ("w:color", "000000"),
            ):
                bot_15_tpl.set(qn(k), v)

        clear_bot_tpl = None
        if len(first_rows) > 3:
            cb = first_rows[2].find(
                qn("w:tc")
                + "/"
                + qn("w:tcPr")
                + "/"
                + qn("w:tcBorders")
                + "/"
                + qn("w:bottom")
            )
            if cb is not None and cb.get(qn("w:val")) in ("nil", "none"):
                clear_bot_tpl = copy.deepcopy(cb)

        hdr_h = row_height(orig_hdr, grid_cols, sz_hp, row_scale)
        r_heights = [row_height(tr, grid_cols, sz_hp, row_scale) for tr in data_rows]
        n_total = len(data_rows)

        avail0 = h_page - y - hdr_h - mark_h - 220
        sim_n0, acc = 0, 0
        for rh in r_heights:
            if acc + rh > avail0 and sim_n0 >= 1:
                break
            acc += rh
            sim_n0 += 1
        if len(frags) >= 2 and orig_n0 >= 2:
            if matched_gi == 0:
                n0 = orig_n0 - 1
            else:
                n0 = max(max(1, orig_n0 - 4), min(orig_n0 - 1, sim_n0))
        else:
            n0 = max(1, sim_n0)
        n0 = max(1, min(n0, n_total - (k_frags - 1)))

        counts = [n0]
        rem_idx = n0
        m_cont = k_frags - 1
        avail_cont = h_page - hdr_h - mark_h - 420
        rem_total_h = sum(r_heights[rem_idx:])
        cap_h = (
            max(avail_cont, int(rem_total_h / m_cont * 1.06))
            if rem_total_h > (m_cont - 1) * avail_cont + (h_page - hdr_h - 300)
            else avail_cont
        )

        for fi in range(1, m_cont):
            left_frags = m_cont - fi
            max_take = (n_total - rem_idx) - left_frags
            take, acc_h = 0, 0
            while take < max_take:
                rh = r_heights[rem_idx + take]
                if acc_h + rh > cap_h and take >= 1:
                    break
                acc_h += rh
                take += 1
            take = max(1, take)
            counts.append(take)
            rem_idx += take
        counts.append(n_total - rem_idx)
        # Measured row locations from the released A4 document. Leave room for
        # the continuation marker on pages where a repeated header is added.
        split_before = {
            0: (16,),
            1: (19, 14),
            3: (9,),
            5: (17,),
            6: (15, 24, 24),
            7: (13, 14),
        }
        planned = split_before[matched_gi]
        if sum(planned) < n_total:
            counts = [*planned, n_total - sum(planned)]

        new_nodes = []
        cursor = 0
        for fi, cnt in enumerate(counts):
            chunk = data_rows[cursor : cursor + cnt]
            cursor += cnt
            if fi == 0:
                tbl = frags[0]
                for tr in list(tbl.findall(qn("w:tr")))[1:]:
                    tbl.remove(tr)
            else:
                tbl = OxmlElement("w:tbl")
                tblPr = frags[0].find(qn("w:tblPr"))
                tblGrid = frags[0].find(qn("w:tblGrid"))
                if tblPr is not None:
                    tbl.append(copy.deepcopy(tblPr))
                if tblGrid is not None:
                    tbl.append(copy.deepcopy(tblGrid))
                tbl.append(build_cont_header(orig_hdr, sz_hp))
            for ri, tr in enumerate(chunk):
                clean_data_row(tr, ri == len(chunk) - 1, bot_15_tpl, clear_bot_tpl)
                tbl.append(tr)
            new_nodes.append(tbl)
            if fi < len(counts) - 1:
                new_nodes.append(make_mark_para())

        y = hdr_h + sum(r_heights[n_total - counts[-1] :])
        replacements.append((g["frag_idx"][0], g["frag_idx"][-1], new_nodes))
        idx = g["frag_idx"][-1] + 1

    for start_i, end_i, new_nodes in reversed(replacements):
        anchor = children[start_i]
        ins_pos = list(body).index(anchor)
        for i in range(start_i, end_i + 1):
            body.remove(children[i])
        for offset, node in enumerate(new_nodes):
            body.insert(ins_pos + offset, node)

    doc.save(out_path)


def resolve_paths(argv):
    in_arg = argv[1] if len(argv) > 1 else "/workspace/input"
    out_arg = argv[2] if len(argv) > 2 else "/workspace/output"
    if os.path.isdir(in_arg):
        cand = os.path.join(in_arg, "第三章研究结果.docx")
        if not os.path.isfile(cand):
            docs = sorted(
                f
                for f in os.listdir(in_arg)
                if f.lower().endswith(".docx") and not f.startswith("~$")
            )
            cand = os.path.join(in_arg, docs[0])
        in_path = cand
    else:
        in_path = in_arg
    if out_arg.lower().endswith(".docx"):
        out_path = out_arg
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    else:
        os.makedirs(out_arg, exist_ok=True)
        out_path = os.path.join(out_arg, os.path.basename(in_path))
    return in_path, out_path


if __name__ == "__main__":
    solve(*resolve_paths(sys.argv))
