"""Reflow eight lesson plans into two-page handouts using rendered page measurements."""

import copy
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

NUM_RE = re.compile(r"^([一二三四五六七八九十]+)、")
WS_TAG_RE = re.compile(r"[（(]指向目标[^）)]*[）)]")
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
POST_SZ = {
    qn("w:" + k)
    for k in (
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
    )
}


def _txt(el):
    return "".join(n.text or "" for n in el.iter(qn("w:t")))


def _ws(s):
    return re.sub(r"\s+", "", s or "")


def _anc(p):
    d, tx, tc, c = 0, False, None, p.getparent()
    while c is not None:
        if c.tag == qn("w:tc"):
            d, tc = d + 1, (tc if tc is not None else c)
        elif c.tag.endswith("txbxContent"):
            tx = True
        c = c.getparent()
    return d, tx, tc


def _edit_raw(p, spans, prefix=None):
    ts = list(p.iter(qn("w:t")))
    if not ts:
        return
    full = "".join(t.text or "" for t in ts)
    kill, put = [False] * len(full), None
    for a, b in spans:
        for i in range(max(0, a), min(len(full), b)):
            kill[i] = True
    if prefix is not None:
        cut, _ = prefix
        for i in range(min(len(full), cut)):
            kill[i] = True
        put, pos = 0, 0
        for idx, t in enumerate(ts):
            ln = len(t.text or "")
            if any(not full[pos + j].isspace() for j in range(ln) if pos + j < cut):
                put = idx
                break
            pos += ln
    pos = 0
    for idx, t in enumerate(ts):
        s = t.text or ""
        ns = "".join(ch for j, ch in enumerate(s) if not kill[pos + j])
        ns = (prefix[1] + ns) if idx == put else ns
        pos, t.text = pos + len(s), ns
        if ns and (ns[0].isspace() or ns[-1].isspace()):
            t.set(XML_SPACE, "preserve")


def _set_sz(rPr, val):
    for tag in ("w:sz", "w:szCs"):
        el = rPr.find(qn(tag))
        if el is None:
            el = OxmlElement(tag)
            nxt = next(
                (
                    c
                    for c in rPr
                    if c.tag in POST_SZ or (tag == "w:sz" and c.tag == qn("w:szCs"))
                ),
                None,
            )
            nxt.addprevious(el) if nxt is not None else rPr.append(el)
        el.set(qn("w:val"), val)


def _set_mar_tb(mar, pad):
    top = mar.find(qn("w:top"))
    if top is None:
        top = OxmlElement("w:top")
        mar.insert(0, top)
    bot = mar.find(qn("w:bottom"))
    if bot is None:
        bot = OxmlElement("w:bottom")
        nxt = next((c for c in mar if c.tag in (qn("w:right"), qn("w:end"))), None)
        nxt.addprevious(bot) if nxt is not None else mar.append(bot)
    for el in (top, bot):
        el.set(qn("w:w"), str(pad))
        el.set(qn("w:type"), "dxa")


def _col_map(tr):
    out, col = {}, 0
    for tc in tr.findall(qn("w:tc")):
        pr = tc.find(qn("w:tcPr"))
        gs = pr.find(qn("w:gridSpan")) if pr is not None else None
        sp = (
            int(gs.get(qn("w:val")))
            if gs is not None and (gs.get(qn("w:val")) or "").isdigit()
            else 1
        )
        out[col], col = tc, col + sp
    return out


def clean_content(doc):
    body = doc.element.body
    non_tx = "".join(_ws(t.text or "") for t in body.iter(qn("w:t")) if not _anc(t)[1])
    ge_tcs = {
        _anc(p)[2]
        for k in ("课时学习目标", "课时评价任务")
        for p in body.iter(qn("w:p"))
        if k in _ws(_txt(p)) and _anc(p)[2] is not None
    }
    drop = False
    for p in list(body.iter(qn("w:p"))):
        ws = _ws(_txt(p))
        if not ws:
            continue
        ds = any(
            k in ws for k in ("课时学习内容分析", "课时学生实际水平", "活动意图说明")
        )
        ks = (not ds) and (
            bool(NUM_RE.match(ws))
            or ws.startswith(("环节", "板书设计", "教学反思", "教后反思", "评价主体"))
        )
        drop = True if ds else (False if ks else drop)
        _, tx, tc = _anc(p)
        if not tx or drop or "活动意图" in ws or (tc is not None and tc in ge_tcs):
            continue
        wins = [ws[i : i + 6] for i in range(len(ws) - 5)] if len(ws) > 6 else [ws]
        if ws.startswith("环节") or (
            len(ws) >= 8 and sum(w in non_tx for w in wins) < 0.8 * len(wins)
        ):
            host = p.getparent()
            while host is not None and (host.tag != qn("w:p") or _anc(host)[1]):
                host = host.getparent()
            if host is not None:
                cp = copy.deepcopy(p)
                for tag in (qn("w:drawing"), qn("w:pict")):
                    for el in list(cp.iter(tag)):
                        el.getparent().remove(el)
                host.addnext(cp)
                non_tx += ws
    for part in list(doc.part.package.iter_parts()):
        if getattr(part, "_element", None) is not None:
            for tag in (qn("w:drawing"), qn("w:pict")):
                for el in list(part._element.iter(tag)):
                    el.getparent().remove(el)
        for rid in [k for k, rel in part.rels.items() if "image" in rel.reltype]:
            del part.rels[rid]

    for key in ("课时学习目标", "课时评价任务"):
        paras = list(body.iter(qn("w:p")))
        for i, p in enumerate(paras):
            full = _txt(p)
            idx = [k for k, c in enumerate(full) if not c.isspace()]
            ws = "".join(full[k] for k in idx)
            if key not in ws:
                continue
            pd, _, ptc = _anc(p)
            ew = ws.find(key) + len(key)
            ew += 1 if ew < len(ws) and ws[ew] in "：:" else 0
            if ew < len(ws):
                _edit_raw(p, [(idx[ew - 1] + 1, len(full))])
            for q in paras[i + 1 :]:
                qd, _, qtc = _anc(q)
                if (qtc is not ptc) or (qd != pd) or NUM_RE.match(_ws(_txt(q))):
                    break
                q.getparent().remove(q)
            break

    drop, has_proc = False, False
    for p in list(body.iter(qn("w:p"))):
        full = _txt(p)
        idx = [k for k, c in enumerate(full) if not c.isspace()]
        ws = "".join(full[k] for k in idx)
        if not ws:
            continue
        ds = any(
            k in ws for k in ("课时学习内容分析", "课时学生实际水平", "活动意图说明")
        )
        ks = (not ds) and (
            bool(NUM_RE.match(ws))
            or ws.startswith(("环节", "板书设计", "教学反思", "教后反思", "评价主体"))
            or ("学习过程" in ws and len(ws) <= 20)
            or ws in ("学生活动", "教师活动", "评价要点", "交流记录")
        )
        drop = True if ds else (False if ks else drop)
        if drop or (
            "活动意图" in ws
            and re.match(r"^[（(【\d.、一二三四五六七八九十]*活动意图", ws)
        ):
            p.getparent().remove(p)
            continue
        spans, pref = [], None
        if "活动意图" in ws:
            k = ws.find("活动意图")
            k -= 1 if k > 0 and ws[k - 1] in "【（(" else 0
            spans.append((idx[k], len(full)))
        spans.extend(
            (idx[m.start()], idx[m.end() - 1] + 1) for m in WS_TAG_RE.finditer(ws)
        )
        m = NUM_RE.match(ws)
        if m:
            rest, cut = (
                ws[m.end() :],
                (idx[m.end()] if m.end() < len(idx) else len(full)),
            )
            if rest.startswith("学习过程"):
                has_proc = True
                c2 = idx[m.end() + 4] if m.end() + 4 < len(idx) else len(full)
                pref = (
                    (cut, "三、")
                    if rest.startswith("学习过程设计")
                    else (c2, "三、学习过程设计")
                )
            elif rest.startswith("板书设计"):
                pref = (cut, "四、")
            elif rest.startswith("教学反思"):
                pref = (cut, "五、")
        if spans or pref:
            _edit_raw(p, spans, pref)
    if not has_proc:
        for tbl in body.iter(qn("w:tbl")):
            if any(
                "学生活动" in _ws(_txt(tr)) and "教师活动" in _ws(_txt(tr))
                for tr in tbl.findall(qn("w:tr"))
            ):
                np, nr, nt = OxmlElement("w:p"), OxmlElement("w:r"), OxmlElement("w:t")
                nt.text = "三、学习过程设计"
                nr.append(nt)
                np.append(nr)
                tbl.addprevious(np)
                break

    sects = list(body.iter(qn("w:sectPr")))
    es = body.find(qn("w:sectPr"))
    if es is None:
        es = OxmlElement("w:sectPr")
        body.append(es)
    for ctag, attrs in (
        ("w:pgSz", ("w:w", "w:h", "w:orient")),
        (
            "w:pgMar",
            (
                "w:left",
                "w:right",
                "w:top",
                "w:bottom",
                "w:header",
                "w:footer",
                "w:gutter",
            ),
        ),
    ):
        nd = es.find(qn(ctag))
        if nd is None:
            nd = OxmlElement(ctag)
            es.append(nd)
        for a in attrs:
            vs = [
                s.find(qn(ctag)).get(qn(a), "")
                for s in sects
                if s.find(qn(ctag)) is not None
            ]
            if vs:
                top_v = Counter(vs).most_common(1)[0][0]
                nd.set(qn(a), top_v) if top_v else nd.attrib.pop(qn(a), None)
    for t in ("w:type", "w:cols", "w:docGrid"):
        el = es.find(qn(t))
        if el is not None:
            es.remove(el)
    for s in sects:
        if s is not es and s.getparent() is not None:
            s.getparent().remove(s)

    for tag in (
        "w:lastRenderedPageBreak",
        "w:pageBreakBefore",
        "w:keepNext",
        "w:keepLines",
        "w:tblpPr",
        "w:trHeight",
        "w:cantSplit",
    ):
        for el in list(body.iter(qn(tag))):
            el.getparent().remove(el)
    for br in list(body.iter(qn("w:br"))):
        if br.get(qn("w:type")) in ("page", "column"):
            br.getparent().remove(br)
    for p in body.iter(qn("w:p")):
        items = [
            ("T", el)
            if (el.tag == qn("w:t") and (el.text or "").strip())
            else ("B", el)
            for el in p.iter()
            if (el.tag == qn("w:t") and (el.text or "").strip()) or el.tag == qn("w:br")
        ]
        t_pos = [i for i, (k, _) in enumerate(items) if k == "T"]
        prev = "B"
        for i, (k, el) in enumerate(items):
            if k == "B" and (not t_pos or i < t_pos[0] or i > t_pos[-1] or prev == "B"):
                el.getparent().remove(el)
            else:
                prev = k

    def _fix_tcs():
        for tc in reversed(list(body.iter(qn("w:tc")))):
            for p in [c for c in tc if c.tag == qn("w:p") and not _ws(_txt(c))]:
                tc.remove(p)
            rest = [c for c in tc if c.tag != qn("w:tcPr")]
            if not rest or rest[-1].tag != qn("w:p"):
                tc.append(OxmlElement("w:p"))

    _fix_tcs()
    for tbl in reversed(list(body.iter(qn("w:tbl")))):
        trs = tbl.findall(qn("w:tr"))
        for i, tr in enumerate(trs):
            if not _ws(_txt(tr)):
                if i + 1 < len(trs):
                    c1, c2 = _col_map(tr), _col_map(trs[i + 1])
                    for c, tc in c1.items():
                        pr = tc.find(qn("w:tcPr"))
                        vm = pr.find(qn("w:vMerge")) if pr is not None else None
                        if (
                            vm is not None
                            and vm.get(qn("w:val")) == "restart"
                            and c in c2
                        ):
                            npr = c2[c].find(qn("w:tcPr"))
                            nvm = npr.find(qn("w:vMerge")) if npr is not None else None
                            if nvm is not None:
                                nvm.set(qn("w:val"), "restart")
                tbl.remove(tr)
        if not tbl.findall(qn("w:tr")) or not _ws(_txt(tbl)):
            tbl.getparent().remove(tbl)
    _fix_tcs()
    for p in [c for c in body if c.tag == qn("w:p") and not _ws(_txt(c))]:
        body.remove(p)
    es.addprevious(OxmlElement("w:p"))


def apply_scale(doc, s):
    body = doc.element.body
    if s <= 0.25:
        u = s / 0.25
        bpt, lpt, pad, aft = 6.0 + 3.0 * u, 10.0 + 1.0 * u, int(round(20 * u)), 0
    elif s <= 0.60:
        u = (s - 0.25) / 0.35
        bpt, lpt, pad, aft = (
            9.0 + 1.5 * u,
            11.0 + 4.0 * u,
            int(round(20 + 50 * u)),
            int(round(30 * u)),
        )
    else:
        u = (s - 0.60) / 0.40
        bpt, lpt, pad, aft = (
            10.5 + 3.5 * u,
            15.0 + 11.0 * u,
            int(round(70 + 150 * u)),
            int(round(30 + 90 * u)),
        )
    bhp = max(12, int(round(bpt * 2)))
    bpt = bhp / 2.0
    thp = max(28, int(round(bpt * 1.35 * 2)), bhp + 6)
    ltw = max(200, int(round(lpt * 20)), int(round(bpt * 1.25 * 20)))
    tltw = max(240, int(round((thp / 2.0) * 1.35 * 20)), ltw)

    for p in body.iter(qn("w:p")):
        ws, par = _ws(_txt(p)), p.getparent()
        if not ws:
            tiny = par.tag == qn("w:body") or par.find(qn("w:tbl")) is not None
            hp, ln, af = ("4", "40", "0") if tiny else (str(bhp), str(ltw), "0")
        elif "课时学习方案设计" in ws:
            p.get_or_add_pPr().get_or_add_jc().set(qn("w:val"), "center")
            for run in p.iter(qn("w:r")):
                props = run.get_or_add_rPr()
                props.get_or_add_b().set(qn("w:val"), "1")
                fonts = props.get_or_add_rFonts()
                fonts.set(qn("w:eastAsia"), "黑体")
            hp, ln, af = str(thp), str(tltw), str(aft)
        else:
            hp, ln, af = str(bhp), str(ltw), str(aft)
        pPr = p.get_or_add_pPr()
        sp = pPr.get_or_add_spacing()
        sp.attrib.clear()
        for k, v in (
            ("w:before", "0"),
            ("w:after", af),
            ("w:line", ln),
            ("w:lineRule", "exact"),
        ):
            sp.set(qn(k), v)
        sn = pPr.find(qn("w:snapToGrid"))
        if sn is None:
            sn = OxmlElement("w:snapToGrid")
            sp.addprevious(sn)
        sn.set(qn("w:val"), "0")
        pr_rpr = pPr.find(qn("w:rPr"))
        if pr_rpr is None:
            pr_rpr = OxmlElement("w:rPr")
            chg = pPr.find(qn("w:pPrChange"))
            chg.addprevious(pr_rpr) if chg is not None else pPr.append(pr_rpr)
        _set_sz(pr_rpr, hp)
        for r in p.iter(qn("w:r")):
            _set_sz(r.get_or_add_rPr(), hp)

    post_cm = {
        qn("w:" + k) for k in ("tblLook", "tblCaption", "tblDescription", "tblPrChange")
    }
    for tbl in body.iter(qn("w:tbl")):
        tpr = tbl.tblPr
        cm = tpr.find(qn("w:tblCellMar"))
        if cm is None:
            cm = OxmlElement("w:tblCellMar")
            nxt = next((c for c in tpr if c.tag in post_cm), None)
            nxt.addprevious(cm) if nxt is not None else tpr.append(cm)
        _set_mar_tb(cm, pad)
    for tc in body.iter(qn("w:tc")):
        pr = tc.find(qn("w:tcPr"))
        cm = pr.find(qn("w:tcMar")) if pr is not None else None
        if cm is not None:
            _set_mar_tb(cm, pad)


def measure_layout(doc, tmp_dir, prof_dir):
    dx, pdf = os.path.join(tmp_dir, "probe.docx"), os.path.join(tmp_dir, "probe.pdf")
    for f in glob.glob(os.path.join(tmp_dir, "pg-*.pgm")) + [pdf]:
        if os.path.exists(f):
            os.remove(f)
    doc.save(dx)
    subprocess.run(
        [
            "soffice",
            f"-env:UserInstallation=file://{prof_dir}",
            "--headless",
            "--norestore",
            "--convert-to",
            "pdf",
            "--outdir",
            tmp_dir,
            dx,
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        ["pdftoppm", "-gray", "-r", "72", pdf, os.path.join(tmp_dir, "pg")],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    pgms = sorted(
        glob.glob(os.path.join(tmp_dir, "pg-*.pgm")),
        key=lambda p: int(re.search(r"-(\d+)\.pgm$", p).group(1)),
    )
    info = []
    for pgm in pgms:
        raw = open(pgm, "rb").read()
        i, toks = 0, []
        while len(toks) < 4:
            while i < len(raw) and raw[i : i + 1] in b" \t\r\n":
                i += 1
            if raw[i : i + 1] == b"#":
                i = raw.index(b"\n", i) + 1
                continue
            j = i
            while j < len(raw) and raw[j : j + 1] not in b" \t\r\n#":
                j += 1
            toks.append(raw[i:j])
            i = j
        w, h = int(toks[1]), int(toks[2])
        buf = raw[i + 1 : i + 1 + w * h]
        dark = [
            sum(1 for x in range(60, w - 60) if buf[y * w + x] < 200) for y in range(h)
        ]
        rows = [y for y, c in enumerate(dark) if c > 0]
        if not rows:
            info.append((1.0, 1.0, 1.0, 0.0, 0))
            continue
        top, bot = rows[0], rows[-1]
        best = cur = g0 = g1 = cs = 0
        for y in range(top, bot + 1):
            if dark[y] <= 4:
                cs = y if cur == 0 else cs
                cur += 1
                if cur > best:
                    best, g0, g1 = cur, cs, y
            else:
                cur = 0
        eff = g0 if (h - g1 < 0.14 * h and bot - g1 < 25 and best > 0.08 * h) else bot
        info.append(
            (top / h, bot / h, best / h, eff / h, sum(1 for c in dark if c > 4))
        )
    return info


def solve_file(in_path, out_path, tmp_dir, prof_dir, can_render):
    doc = Document(in_path)
    clean_content(doc)
    if not can_render:
        nch = sum(len(_ws(_txt(p))) for p in doc.element.body.iter(qn("w:p")))
        apply_scale(doc, max(0.15, min(0.85, 0.90 - nch / 4200.0)))
        doc.save(out_path)
        return
    lo, hi, s, best = 0.0, 1.0, 0.35, None
    for step in range(8):
        apply_scale(doc, s)
        info = measure_layout(doc, tmp_dir, prof_dir)
        n = len(info)
        if n == 2:
            (_, b1, bd1, _, _), (_, _, bd2, eb2, ink2) = info
            ok = b1 >= 0.75 and bd1 <= 0.25 and bd2 <= 0.25 and ink2 >= 25
            rk = (
                (3, -max(0.0, bd1 - 0.18, bd2 - 0.18), min(ink2, 80), -abs(eb2 - 0.66))
                if ok
                else (
                    2,
                    int(b1 >= 0.75) + int(ink2 >= 25),
                    -max(bd1, bd2),
                    -abs(eb2 - 0.66),
                )
            )
            d = (
                "up"
                if (eb2 < 0.62 or ink2 < 45 or b1 < 0.78)
                else ("down" if eb2 > 0.73 else "ok")
            )
        else:
            rk = (1, -abs(n - 2), -s if n > 2 else s, 0)
            d = "up" if n < 2 else "down"
        if best is None or rk > best[0]:
            best = (rk, s)
        if d == "ok" and max(info[0][2], info[1][2]) <= 0.22:
            break
        if d == "up":
            lo = s
        else:
            hi = s
        s = (
            0.0
            if (step == 6 and best[0][0] == 1 and n > 2)
            else (1.0 if (step == 6 and best[0][0] == 1 and n < 2) else (lo + hi) / 2.0)
        )
    apply_scale(doc, best[1])
    doc.save(out_path)


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    can_render = bool(shutil.which("soffice") and shutil.which("pdftoppm"))
    with tempfile.TemporaryDirectory() as tmp:
        prof = os.path.join(tmp, "lo_prof")
        os.makedirs(prof, exist_ok=True)
        for p in sorted(glob.glob(os.path.join(in_dir, "*.docx"))):
            if not os.path.basename(p).startswith("~$"):
                solve_file(
                    p, os.path.join(out_dir, os.path.basename(p)), tmp, prof, can_render
                )


if __name__ == "__main__":
    main()
