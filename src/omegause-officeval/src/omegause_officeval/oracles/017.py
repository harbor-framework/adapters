"""Add the geography workbook contents and update its PDF page numbers."""

import os
import re
import subprocess
import sys
import tempfile
import unicodedata
import zlib
from lxml import etree

BODY_LEFT, BODY_RIGHT = 44.0, 551.5
DEFAULT_HDR = "七年级地理导学案·项目化学习任务单"
TOC_SPEC = [
    ("intro", "学习结构说明", "学习结构说明", "学习结构说明", 3),
    ("unit", "第一单元", "地球与地图", "单元一", 4),
    ("task", "任务1", "认识地球与经纬网", "任务1", 4),
    ("task", "任务2", "地图三要素与方向", "任务2", 5),
    ("task", "任务3", "等高线地形图", "任务3", 6),
    ("unit", "第二单元", "陆地与海洋", "单元二", 8),
    ("task", "任务4", "七大洲与四大洋", "任务4", 8),
    ("task", "任务5", "海陆变迁与板块运动", "任务5", 8),
    ("unit", "第三单元", "天气与气候", "单元三", 10),
    ("task", "任务6", "天气预报与空气质量", "任务6", 10),
    ("task", "任务7", "气温曲线与降水柱状图", "任务7", 11),
    ("task", "任务8", "世界气候类型与生活", "任务8", 12),
    ("unit", "第四单元", "居民与聚落", "单元四", 13),
    ("task", "任务9", "人口分布与聚落形成", "任务9", 13),
    ("task", "任务10", "聚落发展与可持续生活", "任务10", 14),
    ("project", "期中项目", "校园导览图制作任务", "期中项目", 15),
    ("project", "期末项目", "家乡聚落观察报告", "期末项目", 16),
    ("project", "全册学习档案袋", "阶段复盘与成长记录", "全册学习档案袋", 17),
]


def norm(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", s or ""))


def sample_green(img_path):
    if img_path and os.path.isfile(img_path):
        try:
            from PIL import Image

            im = Image.open(img_path).convert("RGB")
            im.thumbnail((240, 240))
            cnt = {}
            for r, g, b in im.get_flattened_data():
                if 15 <= r <= 55 and 142 <= g <= 158 and 52 <= b <= 78:
                    k = (r // 4 * 4 + 2, g // 4 * 4 + 2, b // 4 * 4 + 2)
                    cnt[k] = cnt.get(k, 0) + 1
            if cnt:
                return max(cnt.items(), key=lambda kv: kv[1])[0]
        except Exception:
            pass
    return (38, 150, 64)


def bbox_pages(pdf_path):
    xml = subprocess.check_output(
        ["pdftotext", "-bbox", pdf_path, "-"], stderr=subprocess.DEVNULL
    )
    doc = etree.HTML(xml)
    pages = []
    for pg in doc.xpath("//page"):
        pw = float(pg.get("width") or 595.0)
        ph = float(pg.get("height") or 842.0)
        words = []
        for w in pg.xpath(".//word"):
            words.append(
                (
                    float(w.get("xmin") or w.get("xMin") or 0.0),
                    float(w.get("ymin") or w.get("yMin") or 0.0),
                    float(w.get("xmax") or w.get("xMax") or 0.0),
                    float(w.get("ymax") or w.get("yMax") or 0.0),
                    w.text or "",
                )
            )
        pages.append((pw, ph, words))
    return pages


def derive_toc_pages(pages_info):
    resolved = []
    for kind, label, name, bar_key, fb_pno in TOC_SPEC:
        found = None
        start_op = 2 if kind == "intro" else 3
        for min_h in (12.8, 11.2):
            for op in range(start_op, len(pages_info) + 1):
                words = pages_info[op - 1][2]
                tall = [w for w in words if (w[3] - w[1]) >= min_h]
                if not tall:
                    continue
                lines = []
                for w in sorted(tall, key=lambda z: ((z[1] + z[3]) / 2.0, z[0])):
                    cy = (w[1] + w[3]) / 2.0
                    if lines and abs(cy - lines[-1][0]) <= 6.0:
                        lines[-1][1].append(w)
                    else:
                        lines.append([cy, [w]])
                for cy, grp in lines:
                    same_ln = [w for w in words if abs((w[1] + w[3]) / 2.0 - cy) <= 6.0]
                    ltxt = norm(
                        "".join(w[4] for w in sorted(same_ln, key=lambda z: z[0]))
                    )
                    if kind == "task":
                        if (
                            re.search(rf"{re.escape(bar_key)}(?!\d)", ltxt)
                            and norm(name)[:4] in ltxt
                        ):
                            found = op + 1
                            break
                    elif norm(bar_key) in ltxt:
                        found = op + 1
                        break
                if found:
                    break
            if found:
                break
        resolved.append((kind, label, name, found or fb_pno))
    return resolved


def build_overlay_pdf(
    pdf_path, pw, ph, fam, green, entries, header, hdr_right, hdr_top, footer_top
):
    import ctypes as C
    from xml.etree import ElementTree as X

    cairo = C.CDLL("libcairo.so.2")
    rsvg = C.CDLL("librsvg-2.so.2")
    gobject = C.CDLL("libgobject-2.0.so.0")
    ptr = C.c_void_p
    double = C.c_double

    class Rect(C.Structure):
        _fields_ = [(n, double) for n in ("x", "y", "width", "height")]

    cairo.cairo_pdf_surface_create.argtypes = [C.c_char_p, double, double]
    cairo.cairo_pdf_surface_create.restype = ptr
    cairo.cairo_create.argtypes = [ptr]
    cairo.cairo_create.restype = ptr
    cairo.cairo_show_page.argtypes = [ptr]
    cairo.cairo_destroy.argtypes = [ptr]
    cairo.cairo_surface_finish.argtypes = [ptr]
    cairo.cairo_surface_destroy.argtypes = [ptr]
    rsvg.rsvg_handle_new_from_data.argtypes = [C.c_char_p, C.c_size_t, ptr]
    rsvg.rsvg_handle_new_from_data.restype = ptr
    rsvg.rsvg_handle_render_document.argtypes = [ptr, ptr, C.POINTER(Rect), ptr]
    rsvg.rsvg_handle_render_document.restype = C.c_int
    gobject.g_object_unref.argtypes = [ptr]

    surface = cairo.cairo_pdf_surface_create(os.fsencode(pdf_path), pw, ph)
    ctx = cairo.cairo_create(surface)
    viewport = Rect(0, 0, pw, ph)
    gray = (100, 100, 100)
    black = (0, 0, 0)
    white = (255, 255, 255)

    def xml():
        return X.Element(
            "svg",
            {
                "xmlns": "http://www.w3.org/2000/svg",
                "width": str(pw),
                "height": str(ph),
                "xml:lang": "zh-CN",
            },
        )

    def fill(rgb):
        return "#%02x%02x%02x" % rgb

    def txt(el, x, baseline, label, points, color=black, bold=False, anchor="start"):
        spec = {
            "x": str(x),
            "y": str(baseline),
            "fill": fill(color),
            "font-family": fam,
            "font-size": str(points),
            "font-weight": "bold" if bold else "normal",
            "text-anchor": anchor,
        }
        X.SubElement(el, "text", spec).text = label

    def poly(el, xy, color):
        X.SubElement(
            el,
            "polygon",
            {"fill": fill(color), "points": " ".join(f"{x},{y}" for x, y in xy)},
        )

    def height(points):
        return 0.85 * points

    def width(text, points):
        return (
            sum(
                1.0 if ord(c) > 0x2E80 else (0.224 if c.isspace() else 0.555)
                for c in text
            )
            * points
        )

    def emit(page):
        encoded = X.tostring(page, encoding="utf-8")
        handle = rsvg.rsvg_handle_new_from_data(encoded, len(encoded), None)
        if not handle:
            raise RuntimeError("Could not parse the table of contents SVG")
        try:
            if not rsvg.rsvg_handle_render_document(
                handle, ctx, C.byref(viewport), None
            ):
                raise RuntimeError("Could not render the table of contents to PDF")
            cairo.cairo_show_page(ctx)
        finally:
            gobject.g_object_unref(handle)

    page = xml()
    strips = [
        ([(0, 60), (22, 60), (14, 94), (0, 94)], green),
        ([(25, 60), (31, 60), (23, 94), (17, 94)], (82, 174, 100)),
        ([(34, 60), (39, 60), (31, 94), (26, 94)], (130, 200, 144)),
        ([(42, 60), (46, 60), (38, 94), (34, 94)], (176, 224, 186)),
    ]
    for positions, color in strips:
        poly(page, positions, color)
    txt(page, 52, 88, "目录", 32, green, True)
    poly(
        page,
        [(BODY_LEFT, 102.5), (BODY_RIGHT, 102.5), (BODY_RIGHT, 106), (BODY_LEFT, 106)],
        green,
    )
    for idx, (kind, label, name, number) in enumerate(entries):
        cy = 132 + idx * 36
        title = name
        x = BODY_LEFT
        size = 18
        if kind == "unit":
            poly(
                page,
                [
                    (44, cy - 11.5),
                    (115, cy - 11.5),
                    (126, cy),
                    (115, cy + 11.5),
                    (44, cy + 11.5),
                ],
                green,
            )
            txt(page, 80, cy + 5, label, 14, white, True, "middle")
            x = 134
        elif kind == "task":
            x, size = 84, 16
            title = label + "  " + name
        elif kind == "project":
            poly(page, [(44, cy - 5.5), (53.5, cy), (44, cy + 5.5)], green)
            x = 60
            title = label + "  " + name
        txt(page, x, cy + 6, title, size, bold=(kind != "task"))
        page_number = str(number)
        txt(page, BODY_RIGHT, cy + 6, page_number, 16, anchor="end")
        start = x + width(title, size) + 10
        end = BODY_RIGHT - width(page_number, 16) - 7
        if end > start:
            count = max(2, round((end - start) / 3.1))
            for k in range(count):
                at = start + (end - start) * k / (count - 1)
                X.SubElement(
                    page,
                    "circle",
                    {"cx": str(at), "cy": str(cy + 3), "r": "0.60", "fill": "#737373"},
                )
    emit(page)
    for number in range(1, 18):
        page = xml()
        txt(
            page,
            pw / 2,
            footer_top + height(9),
            f"第{number}页",
            9,
            gray,
            anchor="middle",
        )
        emit(page)
    page = xml()
    txt(page, hdr_right, hdr_top + height(8.5), header, 8.5, gray, anchor="end")
    emit(page)
    cairo.cairo_destroy(ctx)
    cairo.cairo_surface_finish(surface)
    cairo.cairo_surface_destroy(surface)
    return pdf_path


def find_dict(buf, pos=0):
    i = buf.find(b"<<", pos)
    if i < 0:
        return -1, -1
    d, s, esc = 0, 0, False
    j, n = i, len(buf)
    while j < n:
        c = buf[j]
        if s:
            if esc:
                esc = False
            elif c == 92:
                esc = True
            elif c == 40:
                s += 1
            elif c == 41:
                s -= 1
            j += 1
        elif c == 40:
            s = 1
            j += 1
        elif buf[j : j + 2] == b"<<":
            d += 1
            j += 2
        elif buf[j : j + 2] == b">>":
            d -= 1
            j += 2
            if d == 0:
                return i, j
        else:
            j += 1
    return i, n


def tokenize_pdf(buf):
    toks, i, n = [], 0, len(buf)
    ws, dlm = b" \t\r\n\x00\x0c", b"()<>[]{}/%"
    while i < n:
        c = buf[i]
        if c in ws:
            i += 1
        elif c == 37:
            j = i + 1
            while j < n and buf[j] not in (10, 13):
                j += 1
            i = j
        elif c == 40:
            j, d, esc = i + 1, 1, False
            while j < n and d > 0:
                b = buf[j]
                if esc:
                    esc = False
                elif b == 92:
                    esc = True
                elif b == 40:
                    d += 1
                elif b == 41:
                    d -= 1
                j += 1
            toks.append(("str", buf[i:j], i, j))
            i = j
        elif c == 60:
            if i + 1 < n and buf[i + 1] == 60:
                toks.append(("<<", b"<<", i, i + 2))
                i += 2
            else:
                j = buf.find(b">", i + 1)
                j = n if j < 0 else j + 1
                toks.append(("hex", buf[i:j], i, j))
                i = j
        elif c == 62 and i + 1 < n and buf[i + 1] == 62:
            toks.append((">>", b">>", i, i + 2))
            i += 2
        elif c in (91, 93):
            toks.append((chr(c), buf[i : i + 1], i, i + 1))
            i += 1
        elif c == 47:
            j = i + 1
            while j < n and buf[j] not in ws and buf[j] not in dlm:
                j += 1
            toks.append(("name", buf[i:j], i, j))
            i = j
        else:
            j = i + 1
            while j < n and buf[j] not in ws and buf[j] not in dlm:
                j += 1
            raw = buf[i:j]
            if raw == b"BI":
                m = re.search(rb"[\s]EI(?=[\s()<>[\]{}/%]|$)", buf[j:])
                j = (j + m.end()) if m else n
                toks.append(("bi", buf[i:j], i, j))
            else:
                toks.append(("tok", raw, i, j))
            i = j
    return toks


def dict_entries(raw_dict):
    d0, d1 = find_dict(raw_dict)
    dbytes = raw_dict[d0:d1]
    toks = tokenize_pdf(dbytes)
    out, i, nt = [], 1, len(toks)
    while i < nt and toks[i][0] != ">>":
        k = toks[i][1]
        i += 1
        if i >= nt or toks[i][0] == ">>":
            break
        v0, t0 = toks[i][2], toks[i][0]
        if t0 in ("<<", "["):
            dd, da = (1, 0) if t0 == "<<" else (0, 1)
            i += 1
            while i < nt and (dd > 0 or da > 0):
                tk = toks[i][0]
                if tk == "<<":
                    dd += 1
                elif tk == ">>":
                    dd -= 1
                elif tk == "[":
                    da += 1
                elif tk == "]":
                    da -= 1
                i += 1
            v1 = toks[i - 1][3]
        elif (
            t0 == "tok"
            and toks[i][1].isdigit()
            and i + 2 < nt
            and toks[i + 1][0] == "tok"
            and toks[i + 1][1].isdigit()
            and toks[i + 2][1] == b"R"
        ):
            v1 = toks[i + 2][3]
            i += 3
        else:
            v1 = toks[i][3]
            i += 1
        out.append((k, d0 + v0, d0 + v1))
    return out


def dict_get(dbytes, key):
    for k, v0, v1 in dict_entries(dbytes):
        if k == key:
            return dbytes[v0:v1]
    return None


def dict_set(dbytes, key, val_bytes):
    for k, v0, v1 in dict_entries(dbytes):
        if k == key:
            return dbytes[:v0] + val_bytes + dbytes[v1:]
    d0, _ = find_dict(dbytes)
    return dbytes[: d0 + 2] + b" " + key + b" " + val_bytes + b" " + dbytes[d0 + 2 :]


def resolve_val(objs, val):
    if val and re.fullmatch(rb"\d+\s+\d+\s+R", val.strip()):
        return objs[int(val.split()[0])]
    return val


def parse_flat_pdf(path):
    data = open(path, "rb").read()
    xref_pos = int(list(re.finditer(rb"startxref\s+(\d+)", data))[-1].group(1))
    t_pos = data.find(b"trailer", xref_pos)
    td0, td1 = find_dict(data, t_pos)
    trailer = data[td0:td1]
    offsets = {}
    lines = data[xref_pos:t_pos].splitlines()
    idx = 1
    while idx < len(lines):
        hdr = lines[idx].split()
        idx += 1
        if len(hdr) != 2:
            continue
        first, cnt = int(hdr[0]), int(hdr[1])
        for k in range(cnt):
            pts = lines[idx + k].split()
            if len(pts) >= 3 and pts[2] == b"n" and int(pts[0]) > 0:
                offsets[first + k] = int(pts[0])
        idx += cnt
    srt = sorted(offsets.items(), key=lambda kv: kv[1])
    objs = {}
    for pos_i, (oid, off) in enumerate(srt):
        lim = srt[pos_i + 1][1] if pos_i + 1 < len(srt) else xref_pos
        chunk = data[off:lim]
        hm = re.match(rb"\s*\d+\s+\d+\s+obj\b", chunk)
        objs[oid] = chunk[hm.end() : chunk.rfind(b"endobj")].strip()
    root_id = int(dict_get(trailer, b"/Root").split()[0])
    return objs, root_id


def collect_pages(objs, nid):
    d = objs[nid]
    t = dict_get(d, b"/Type") or b""
    if re.fullmatch(rb"/Page", t.strip()):
        return [nid]
    kids = resolve_val(objs, dict_get(d, b"/Kids")) or b""
    out = []
    for m in re.finditer(rb"(\d+)\s+\d+\s+R", kids):
        out.extend(collect_pages(objs, int(m.group(1))))
    return out


def read_stream(objs, sid):
    raw = objs[sid]
    d0, d1 = find_dict(raw)
    dbytes = raw[d0:d1]
    sm = re.search(rb"stream(?:\r\n|\n)", raw[d1:])
    if not sm:
        return b""
    s0, s1 = d1 + sm.end(), raw.rfind(b"endstream")
    buf = raw[s0:s1]
    lv = resolve_val(objs, dict_get(dbytes, b"/Length"))
    if lv and lv.strip().isdigit() and int(lv.strip()) <= len(buf):
        buf = buf[: int(lv.strip())]
    elif buf.endswith(b"\r\n"):
        buf = buf[:-2]
    elif buf.endswith((b"\n", b"\r")):
        buf = buf[:-1]
    if b"FlateDecode" in (dict_get(dbytes, b"/Filter") or b""):
        try:
            return zlib.decompress(buf)
        except zlib.error:
            return zlib.decompress(buf.rstrip(b"\r\n"))
    return buf


def content_sids(objs, pdict):
    cv = dict_get(pdict, b"/Contents") or b""
    ids = [int(x) for x in re.findall(rb"(\d+)\s+\d+\s+R", cv)]
    if len(ids) == 1 and objs[ids[0]].lstrip().startswith(b"["):
        ids = [int(x) for x in re.findall(rb"(\d+)\s+\d+\s+R", objs[ids[0]])]
    return ids


def make_stream_obj(plain, extra_hdr=b""):
    comp = zlib.compress(plain)
    return (
        f"<< {extra_hdr.decode('latin1')} /Length {len(comp)} /Filter /FlateDecode >>\nstream\n".encode(
            "latin1"
        )
        + comp
        + b"\nendstream"
    )


def mat_mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return [
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    ]


def filter_stream(
    buf, page_h=842.0, cut_y=None, drop_all_paint=False, drop_bg_fill=False
):
    toks = tokenize_pdf(buf)
    ctm = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
    tm = list(ctm)
    tlm = list(ctm)
    tl, stk, args, path_pts, reps = 0.0, [], [], [], []
    i, nt = 0, len(toks)
    while i < nt:
        tk, raw, s0, s1 = toks[i]
        if tk in ("[", "<<"):
            cl = "]" if tk == "[" else ">>"
            d, j = 1, i + 1
            while j < nt and d > 0:
                if toks[j][0] == tk:
                    d += 1
                elif toks[j][0] == cl:
                    d -= 1
                j += 1
            args.append(
                (
                    "arr" if tk == "[" else "dict",
                    buf[s0 : toks[j - 1][3]],
                    s0,
                    toks[j - 1][3],
                )
            )
            i = j
            continue
        i += 1
        if tk in ("str", "hex", "name", "bi"):
            args.append((tk, raw, s0, s1))
            continue
        try:
            args.append(("num", float(raw), s0, s1))
            continue
        except ValueError:
            op = raw
        nums = [a[1] for a in args if a[0] == "num"]
        if op == b"q":
            stk.append(list(ctm))
        elif op == b"Q" and stk:
            ctm = stk.pop()
        elif op == b"cm" and len(nums) >= 6:
            ctm = mat_mul(nums[-6:], ctm)
        elif op == b"BT":
            tm = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
            tlm = list(tm)
        elif op == b"Tm" and len(nums) >= 6:
            tlm = nums[-6:]
            tm = list(tlm)
        elif op in (b"Td", b"TD") and len(nums) >= 2:
            if op == b"TD":
                tl = -nums[-1]
            tlm = mat_mul([1.0, 0.0, 0.0, 1.0, nums[-2], nums[-1]], tlm)
            tm = list(tlm)
        elif op == b"TL" and nums:
            tl = nums[-1]
        elif op == b"T*":
            tlm = mat_mul([1.0, 0.0, 0.0, 1.0, 0.0, -tl], tlm)
            tm = list(tlm)
        elif op in (b"m", b"l") and len(nums) >= 2:
            p = mat_mul([1, 0, 0, 1, nums[-2], nums[-1]], ctm)
            path_pts.append((p[4], p[5]))
        elif op == b"re" and len(nums) >= 4:
            x, y, w, h = nums[-4:]
            p0 = mat_mul([1, 0, 0, 1, x, y], ctm)
            p1 = mat_mul([1, 0, 0, 1, x + w, y + h], ctm)
            path_pts.extend([(p0[4], p0[5]), (p1[4], p1[5])])
        elif op in (b"f", b"f*", b"F", b"B", b"B*", b"b", b"b*", b"S", b"s", b"n"):
            if drop_all_paint and op != b"n":
                reps.append((s0, s1, b"n"))
            elif drop_bg_fill and op in (b"f", b"f*", b"F") and path_pts:
                xs, ys = [p[0] for p in path_pts], [p[1] for p in path_pts]
                if (max(xs) - min(xs)) > 550.0 and (max(ys) - min(ys)) > 750.0:
                    reps.append((s0, s1, b"n"))
            path_pts = []
        elif op in (b"Tj", b"TJ", b"'", b'"') and cut_y is not None:
            if op in (b"'", b'"'):
                tlm = mat_mul([1.0, 0.0, 0.0, 1.0, 0.0, -tl], tlm)
                tm = list(tlm)
            pos = mat_mul(tm, ctm)
            if (page_h - pos[5]) >= cut_y and args:
                t = args[-1]
                reps.append((t[2], t[3], b"[]" if t[0] == "arr" else b"()"))
        args = []

    if not reps:
        return buf, 0
    out = bytearray(buf)
    for r0, r1, val in reversed(reps):
        out[r0:r1] = val
    return bytes(out), len(reps)


def alloc_obj(objs, content):
    nid = max(objs) + 1
    objs[nid] = content
    return nid


def page_to_form_xobj(objs, pid, pw, ph):
    pdict = objs[pid]
    res_raw = dict_get(pdict, b"/Resources") or b"<< >>"
    raw = b"\n".join(read_stream(objs, s) for s in content_sids(objs, pdict))
    cleaned, _ = filter_stream(raw, ph, drop_all_paint=True)
    hdr = (
        f"/Type /XObject /Subtype /Form /BBox [0 0 {pw:.3f} {ph:.3f}] /Resources ".encode(
            "ascii"
        )
        + res_raw
    )
    return alloc_obj(objs, make_stream_obj(cleaned, hdr))


def stamp_xobj(objs, pid, xobj_id, dx=0.0, dy=0.0):
    pdict = objs[pid]
    rdict = resolve_val(objs, dict_get(pdict, b"/Resources")) or b"<< >>"
    xdict = resolve_val(objs, dict_get(rdict, b"/XObject")) or b"<< >>"
    xname = f"/Ov{xobj_id}".encode("ascii")
    new_xdict = dict_set(xdict, xname, f"{xobj_id} 0 R".encode("ascii"))
    new_rdict = dict_set(rdict, b"/XObject", new_xdict)
    res_id = alloc_obj(objs, new_rdict)

    sids = content_sids(objs, pdict)
    cmd = f"q 1 0 0 1 {dx:.3f} {dy:.3f} cm {xname.decode('ascii')} Do Q\n".encode(
        "ascii"
    )
    cmd_id = alloc_obj(objs, make_stream_obj(cmd))
    sids.append(cmd_id)
    arr = b"[" + b" ".join(f"{s} 0 R".encode("ascii") for s in sids) + b"]"
    pdict = dict_set(pdict, b"/Resources", f"{res_id} 0 R".encode("ascii"))
    pdict = dict_set(pdict, b"/Contents", arr)
    objs[pid] = pdict


def utf16_hex(s):
    return b"<FEFF" + s.encode("utf-16-be").hex().upper().encode("ascii") + b">"


def read_pdfinfo_meta(in_pdf):
    meta = {
        "Title": "七年级地理导学案",
        "Author": "地理教研组",
        "Subject": "项目化学习任务单",
    }
    try:
        txt = subprocess.check_output(
            ["pdfinfo", in_pdf], stderr=subprocess.DEVNULL
        ).decode("utf-8", "ignore")
        for ln in txt.splitlines():
            for k in ("Title", "Author", "Subject"):
                if ln.startswith(k + ":"):
                    v = ln.split(":", 1)[1].strip()
                    if v:
                        meta[k] = v
    except Exception:
        pass
    return meta


def write_pdf(path, objs, root_id, info_id):
    max_id = max(objs)
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offs = {}
    for oid in range(1, max_id + 1):
        if oid not in objs:
            continue
        offs[oid] = len(out)
        out.extend(f"{oid} 0 obj\n".encode("ascii"))
        out.extend(objs[oid])
        out.extend(b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {max_id + 1}\n0000000000 65535 f \n".encode("ascii"))
    for oid in range(1, max_id + 1):
        if oid in offs:
            out.extend(f"{offs[oid]:010d} 00000 n \n".encode("ascii"))
        else:
            out.extend(b"0000000000 65535 f \n")
    out.extend(
        (
            f"trailer\n<< /Size {max_id + 1} /Root {root_id} 0 R /Info {info_id} 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    with open(path, "wb") as f:
        f.write(out)


def solve(in_dir="/workspace/input", out_dir="/workspace/output"):
    os.makedirs(out_dir, exist_ok=True)
    pdfs = sorted(
        f
        for f in os.listdir(in_dir)
        if f.lower().endswith(".pdf") and not f.startswith("~")
    )
    imgs = sorted(
        f for f in os.listdir(in_dir) if f.lower().endswith((".png", ".jpg", ".jpeg"))
    )
    in_pdf = os.path.join(in_dir, pdfs[0])
    in_img = os.path.join(in_dir, imgs[0]) if imgs else None
    out_pdf = os.path.join(
        out_dir, unicodedata.normalize("NFC", os.path.basename(in_pdf))
    )

    orig_pages = bbox_pages(in_pdf)
    pw, ph, p2_words = orig_pages[1]
    hdr_ws = [w for w in p2_words if w[3] < 50.0]
    ref_hdr_x1 = max((w[2] for w in hdr_ws), default=551.0)
    ref_hdr_y0 = min((w[1] for w in hdr_ws), default=36.0)
    hdr_txt = DEFAULT_HDR

    ftr_ws_p2 = [
        w for w in p2_words if w[1] > 782.0 and w[2] >= 200.0 and w[0] <= 400.0
    ]
    ref_ftr_y0 = min(804.0, max(791.0, min((w[1] for w in ftr_ws_p2), default=796.0)))
    p1_ftr_txt = norm(
        "".join(
            w[4]
            for w in orig_pages[0][2]
            if w[1] > 782.0 and w[2] >= 200.0 and w[0] <= 400.0
        )
    )
    p1_has_no = bool(re.search(r"第1页", p1_ftr_txt))

    fam = "Noto Sans CJK SC"
    g_main = sample_green(in_img)
    entries = derive_toc_pages(orig_pages)
    meta = read_pdfinfo_meta(in_pdf)

    with tempfile.TemporaryDirectory() as td:
        gen_pdf = build_overlay_pdf(
            os.path.join(td, "gen.pdf"),
            pw,
            ph,
            fam,
            g_main,
            entries,
            hdr_txt,
            ref_hdr_x1,
            ref_hdr_y0,
            ref_ftr_y0,
        )
        gen_pages = bbox_pages(gen_pdf)
        gh_ws = [w for w in gen_pages[18][2] if w[3] < 80.0]
        hdr_dx = ref_hdr_x1 - max((w[2] for w in gh_ws), default=ref_hdr_x1)
        hdr_dy = min((w[1] for w in gh_ws), default=ref_hdr_y0) - ref_hdr_y0

        gf_ws = [w for w in gen_pages[2][2] if w[1] > 760.0]
        ftr_dy = min((w[1] for w in gf_ws), default=ref_ftr_y0) - ref_ftr_y0

        comb_pdf = os.path.join(td, "comb.pdf")
        subprocess.run(["pdfunite", in_pdf, gen_pdf, comb_pdf], check=True)
        objs, root_id = parse_flat_pdf(comb_pdf)
        n_orig = len(orig_pages)
        all_pids = collect_pages(
            objs, int(dict_get(objs[root_id], b"/Pages").split()[0])
        )

        orig_pids = all_pids[:n_orig]
        toc_pid = all_pids[n_orig]
        ftr_pids = all_pids[n_orig + 1 : n_orig + 18]  # 1..17
        hdr_pid = all_pids[n_orig + 18]

        # Clean full-page white background fill on TOC page and stamp header + page-2 footer
        toc_raw = b"\n".join(
            read_stream(objs, s) for s in content_sids(objs, objs[toc_pid])
        )
        toc_clean, _ = filter_stream(toc_raw, ph, drop_bg_fill=True)
        toc_sid = alloc_obj(objs, make_stream_obj(b"q\n" + toc_clean + b"\nQ\n"))
        objs[toc_pid] = dict_set(
            objs[toc_pid], b"/Contents", f"{toc_sid} 0 R".encode("ascii")
        )
        stamp_xobj(
            objs, toc_pid, page_to_form_xobj(objs, hdr_pid, pw, ph), hdr_dx, hdr_dy
        )
        stamp_xobj(
            objs, toc_pid, page_to_form_xobj(objs, ftr_pids[1], pw, ph), 0.0, ftr_dy
        )

        if not p1_has_no:
            p1_raw = b"\n".join(
                read_stream(objs, s) for s in content_sids(objs, objs[orig_pids[0]])
            )
            p1_sid = alloc_obj(objs, make_stream_obj(b"q\n" + p1_raw + b"\nQ\n"))
            objs[orig_pids[0]] = dict_set(
                objs[orig_pids[0]], b"/Contents", f"{p1_sid} 0 R".encode("ascii")
            )
            stamp_xobj(
                objs,
                orig_pids[0],
                page_to_form_xobj(objs, ftr_pids[0], pw, ph),
                0.0,
                ftr_dy,
            )

        # Shift original pages 2..16 -> output pages 3..17 and renumber footers
        for idx in range(1, n_orig):
            pid = orig_pids[idx]
            _, cur_h, pwords = orig_pages[idx]
            body_ymax = max((w[3] for w in pwords if w[1] <= 782.0), default=775.0)
            ftr_ymin = min((w[1] for w in pwords if w[1] > 782.0), default=792.0)
            cut_y = max(body_ymax + 1.0, ftr_ymin - 2.0, 785.0)

            raw = b"\n".join(
                read_stream(objs, s) for s in content_sids(objs, objs[pid])
            )
            cleaned, _ = filter_stream(raw, cur_h, cut_y=cut_y)
            csid = alloc_obj(objs, make_stream_obj(b"q\n" + cleaned + b"\nQ\n"))
            objs[pid] = dict_set(objs[pid], b"/Contents", f"{csid} 0 R".encode("ascii"))
            fxid = page_to_form_xobj(objs, ftr_pids[idx + 1], pw, ph)
            stamp_xobj(objs, pid, fxid, 0.0, ftr_dy)

        final_pids = [orig_pids[0], toc_pid] + orig_pids[1:]
        pages_id = int(dict_get(objs[root_id], b"/Pages").split()[0])
        for pid in final_pids:
            objs[pid] = dict_set(
                objs[pid], b"/Parent", f"{pages_id} 0 R".encode("ascii")
            )
        kids_str = (
            b"[" + b" ".join(f"{pid} 0 R".encode("ascii") for pid in final_pids) + b"]"
        )
        pnode = dict_set(objs[pages_id], b"/Kids", kids_str)
        pnode = dict_set(pnode, b"/Count", f"{len(final_pids)}".encode("ascii"))
        objs[pages_id] = pnode

        info_obj = (
            b"<< /Title "
            + utf16_hex(meta["Title"])
            + b" /Author "
            + utf16_hex(meta["Author"])
            + b" /Subject "
            + utf16_hex(meta["Subject"])
            + b" >>"
        )
        info_id = alloc_obj(objs, info_obj)
        write_pdf(out_pdf, objs, root_id, info_id)


if __name__ == "__main__":
    in_d = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_d = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    solve(in_d, out_d)
