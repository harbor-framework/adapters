#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Template note: 1200题题本错题集.pdf has no text preview in material.txt (scanned raster
# pages of wrong-question excerpts with skew, top blank space, and irregular gaps).
# To preserve exact source clarity ("清晰度不变") deterministically without external OCR/VLM
# calls, pages are rendered at >=520 dpi, white-balanced, rigidly deskewed, segmented into
# question/material units with 1-line inter-question spacing, and reflowed onto A4 portrait.

import io
import os
import subprocess
import sys
import tempfile
import cv2
import numpy as np
from PIL import Image

try:
    import pypdfium2 as pdfium
except ImportError:
    pdfium = None

W_A4, H_A4 = 4300, 6081  # 210x297mm at ~520.07 dpi (>=500 dpi)
MARGIN, W_MAX, W_COL, H_USE = 369, 3562, 3480, 5343  # 18.0mm top/bottom/left margins


def _runs(mask, min_len=1):
    idx = np.flatnonzero(mask)
    if not idx.size:
        return []
    segs = np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1)
    return [(int(s[0]), int(s[-1]) + 1) for s in segs if len(s) >= min_len]


def _merge(runs, max_gap):
    out = []
    for a, b in runs:
        if out and a - out[-1][1] <= max_gap:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def _best_rot(im_s, lo, hi, step):
    best_th, best_sc = 0.0, -1.0
    for i in range(int(round((hi - lo) / step)) + 1):
        th = lo + step * i
        r = np.asarray(im_s.rotate(th, resample=Image.BICUBIC, fillcolor=255))
        w = np.where(r < 205, 205 - r, 0).astype(np.uint8)
        sc = float(np.var(np.diff(w.sum(axis=1).astype(np.float32))))
        if sc > best_sc:
            best_th, best_sc = th, sc
    return best_th


def _render_pages(pdf_path):
    if pdfium is not None:
        with pdfium.PdfDocument(pdf_path) as document:
            for page in document:
                width, _ = page.get_size()
                scale = min(max(530 / 72, 4400 / width), 5200 / width)
                bitmap = page.render(scale=scale, grayscale=True)
                try:
                    yield bitmap.to_pil().convert("L")
                finally:
                    bitmap.close()
                    page.close()
        return
    with tempfile.TemporaryDirectory() as work:
        subprocess.run(
            ["pdftoppm", "-gray", "-r", "530", pdf_path, os.path.join(work, "p")],
            check=True,
        )
        for name in sorted(os.listdir(work)):
            with Image.open(os.path.join(work, name)) as page:
                yield page.convert("L")


def _align_vertical_rules(gray, *, clipped=False):
    # Repair scan shear from the table grid. Vertical deskew is independent
    # of the baseline rotation: this affine map leaves every y unchanged.
    height, width = gray.shape
    scale = min(1, 1500 / max(height, width))
    sample = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    if clipped:
        # Preserve subpixel slopes in short, faded ruled blocks. Hough's
        # integer endpoints can round a small shear to zero at this scale.
        lines = cv2.createLineSegmentDetector().detect(sample)[0]
    else:
        ink = cv2.Canny(sample, 80, 160)
        lines = cv2.HoughLinesP(
            ink, 1, np.pi / 1800, threshold=36,
            minLineLength=int(90 * scale * height / 950), maxLineGap=8,
        )
    if lines is None:
        return gray
    candidates = []
    for x0, y0, x1, y1 in lines.reshape(-1, 4):
        dx, dy = float(x1 - x0), float(y1 - y0)
        minimum = max(40, 0.15 * sample.shape[0]) if clipped else 85
        if abs(dy) >= minimum and abs(dx) < abs(dy) * 0.035:
            candidates.append((dx / dy, abs(dy), (x0 + x1) / 2))
    if len(candidates) < 3:
        return gray
    slopes, weights, centers = np.array(candidates).T
    inlier = abs(slopes[:, None] - slopes) < (0.006 if clipped else 0.003)
    if clipped:
        # Continuous table borders are stronger evidence than the short
        # cell segments between horizontal rules.
        weights = weights**2
    support = inlier @ weights
    agreed = inlier[support.argmax()]
    if int(agreed.sum()) < 3 or float(support.max()) < 0.5 * weights.sum():
        return gray
    if clipped and np.ptp(centers[agreed]) < 0.28 * sample.shape[1]:
        return gray
    shear = float(np.average(slopes[agreed], weights=weights[agreed]))
    if abs(shear) < (0.0019 if clipped else 0.0026):
        return gray
    # A cropped table can have ink on both edges. Extend its canvas before
    # the transform, then keep the width extension symmetric at placement.
    pad = int(np.ceil(abs(shear) * height / 2)) + 2 if clipped else 0
    transform = np.array(((1, -shear, shear * height / 2 + pad), (0, 1, 0)), dtype=float)
    return cv2.warpAffine(
        gray, transform, (width + 2 * pad, height), flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT, borderValue=255,
    )


def _clean_deskew(image):
    g = np.array(image, dtype=np.uint8)
    h, w = g.shape
    bh, bw = max(1, int(h * 0.012)), max(1, int(w * 0.012))
    for r in [*range(bh), *range(h - bh, h)]:
        if (g[r] < 205).mean() > 0.45:
            g[r] = 255
    for c in [*range(bw), *range(w - bw, w)]:
        if (g[:, c] < 205).mean() > 0.45:
            g[:, c] = 255
    white, knee = max(215, min(248, int(np.percentile(g, 85)) - 5)), 195
    ramp = np.arange(256, dtype=float)
    alpha = np.clip((ramp - knee) / (white - knee), 0, 1)
    gray_map = np.minimum(ramp + alpha * (255 - ramp), 255).astype(np.uint8)
    g = gray_map[g]
    sw = min(820, w)
    im_s = Image.fromarray(g).resize((sw, max(1, int(h * sw / w))), Image.BILINEAR)
    th = _best_rot(im_s, -8.0, 8.0, 0.25)
    r0 = np.asarray(im_s.rotate(th, resample=Image.BICUBIC, fillcolor=255)).copy()
    bds = _runs((r0 < 205).sum(axis=1) >= 6)
    ths = sorted(b - a for a, b in bds if 4 <= (b - a) <= 45)
    if len(ths) >= 4:
        mh = ths[len(ths) // 2]
        for a, b in bds:
            if (b - a) > 3.0 * mh:
                r0[a:b] = 255
        im_r = Image.fromarray(r0)
        dt = _best_rot(im_r, -0.35, 0.35, 0.05)
        th += _best_rot(im_r, dt - 0.06, dt + 0.06, 0.01)
    else:
        th = _best_rot(im_s, th - 0.35, th + 0.35, 0.05)
        th = _best_rot(im_s, th - 0.06, th + 0.06, 0.01)
    if abs(th) >= 0.02:
        g = np.array(Image.fromarray(g).rotate(th, resample=Image.BICUBIC, expand=True, fillcolor=255))
        g[g >= 246] = 255
    return _align_vertical_rules(g)


def _is_q_start(gs, hc):
    pw = min(gs.shape[1], int(3.5 * hc))
    p = gs[:, :pw] < 210
    yr = _runs(p.sum(axis=1) >= 2)
    if not yr or (yr[-1][1] - yr[0][0]) < 0.45 * hc:
        return False
    ty0, th = yr[0][0], yr[-1][1] - yr[0][0]
    vis, comps, ph = np.zeros_like(p, dtype=bool), [], p.shape[0]
    ys, xs = np.nonzero(p)
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if vis[sy, sx]:
            continue
        vis[sy, sx], q, x0c, x1c, y0c, y1c = True, [(sy, sx)], sx, sx, sy, sy
        for cy, cx in q:
            x0c, x1c, y0c, y1c = min(x0c, cx), max(x1c, cx), min(y0c, cy), max(y1c, cy)
            for ny in (cy - 1, cy, cy + 1):
                if 0 <= ny < ph:
                    for nx in (cx - 1, cx, cx + 1):
                        if 0 <= nx < pw and p[ny, nx] and not vis[ny, nx]:
                            vis[ny, nx] = True
                            q.append((ny, nx))
        if len(q) >= 4:
            comps.append((x0c, y0c, x1c + 1, y1c + 1))
    comps.sort(key=lambda c: c[0])
    for dx0, dy0, dx1, dy1 in comps:
        if (dx1 - dx0) <= 0.42 * hc and (dy1 - dy0) <= 0.42 * hc and (dy0 + dy1) * 0.5 >= ty0 + 0.45 * th and 1.00 * hc <= dx0 <= 2.55 * hc:
            lc = [c for c in comps if c[2] <= dx0 + 2]
            if not (2 <= len(lc) <= 4):
                continue
            lh = max(c[3] for c in lc) - min(c[1] for c in lc)
            if not (0.48 * hc <= lh <= 1.25 * hc) or ((lc[0][2] - lc[0][0]) > 0.52 * hc and len(lc) > 2):
                continue
            rc = [c for c in comps if c[0] >= dx1 - 1]
            if not rc:
                return True
            gr = rc[0][0] - dx1
            if gr < 0.18 * hc and (rc[0][2] - rc[0][0]) < 0.65 * hc and sum(1 for c in rc if c[0] < rc[0][0] + 0.85 * hc) == 1:
                continue
            if gr >= 0.08 * hc:
                return True
    if len(comps) >= 3 and (comps[0][2] - comps[0][0]) <= 0.48 * hc and comps[2][2] <= 2.40 * hc:
        c0, c1, c2 = comps[:3]
        if all(0.48 * hc <= (c[3] - c[1]) <= 1.20 * hc and (c[2] - c[0]) <= 0.72 * hc for c in (c0, c1, c2)):
            gn = (comps[3][0] - c2[2]) if len(comps) > 3 else (pw - c2[2])
            if gn >= 0.36 * hc and max(c1[0] - c0[2], c2[0] - c1[2]) <= 0.25 * hc:
                return True
    return False


def _extract_units(pages_gray):
    crops, metas = [], []
    for g in (_clean_deskew(im) for im in pages_gray):
        h, w = g.shape
        rb = _runs((g < 225).sum(axis=1) >= 10)
        if not rb:
            continue
        y0, y1 = rb[0][0], rb[-1][1]
        cb = [c for c in _merge(_runs((g[y0:y1] < 225).sum(axis=0) >= 8), int(w * 0.02)) if (c[1] - c[0]) >= int(w * 0.006)] or [(0, w)]
        x0, x1 = cb[0][0], cb[-1][1]
        ths = sorted(b - a for a, b in _merge(rb, 6) if int(w * 0.008) <= (b - a) <= int(w * 0.030))
        hc = float(ths[int(len(ths) * 0.45)]) if ths else float(w * 0.016)
        crops.append(g[y0:y1, x0:x1].copy())
        metas.append((x1 - x0, hc))
    med_hc = float(np.median([hc * (W_COL / max(cw, 1)) for cw, hc in metas])) if metas else 68.0
    scaled, hcs, pitches = [], [], []
    for sub, (cw, hc) in zip(crops, metas):
        sc = min((med_hc / max(hc, 1.0)) if hc * (W_COL / max(cw, 1)) > 1.12 * med_hc else (W_COL / max(cw, 1)), W_MAX / max(cw, 1))
        if abs(sc - 1.0) > 0.015:
            nw, nh = max(1, int(round(sub.shape[1] * sc))), max(1, int(round(sub.shape[0] * sc)))
            sub = np.array(Image.fromarray(sub).resize((nw, nh), Image.LANCZOS if sc < 1.0 else Image.BICUBIC))
            sub[sub >= 246] = 255
        g = sub
        bds = _merge(_runs((g < 225).sum(axis=1) >= 10), max(6, int(0.18 * med_hc)))
        shc = [b - a for a, b in bds if 36 <= (b - a) <= 105]
        hcs.extend(shc)
        tb = [a for a, b in bds if 0.55 * med_hc <= (b - a) <= 1.65 * med_hc]
        pitches.extend(b - a for a, b in zip(tb, tb[1:]) if 1.25 * med_hc <= (b - a) <= 2.6 * med_hc)
        scaled.append((sub, g, bds))
    crops.clear()
    hc = float(sorted(hcs)[int(len(hcs) * 0.45)]) if hcs else med_hc
    pitch = int(round(float(np.median(pitches)))) if pitches else int(round(1.75 * hc))
    gap_q = int(round(pitch))
    raw_strips = []
    for p_idx, (sub, g, bds) in enumerate(scaled):
        cw, p_items = sub.shape[1], []
        for cy0, cy1 in _merge(bds, int(0.85 * pitch)):
            cs, cg = sub[cy0:cy1], g[cy0:cy1]
            sb = _merge(_runs((cg < 225).sum(axis=1) >= 10), max(6, int(0.18 * hc)))
            pad_x = 0
            if len(sb) >= 2 and max(b - a for a, b in sb) <= 2.6 * hc:
                sw = min(800, cs.shape[1])
                ims = Image.fromarray(cg).resize((sw, max(1, int(cs.shape[0] * sw / cs.shape[1]))), Image.BILINEAR)
                rth = _best_rot(ims, -2.5, 2.5, 0.20)
                rth = _best_rot(ims, rth - 0.25, rth + 0.25, 0.02)
                if abs(rth) >= 0.12:
                    cs = np.array(Image.fromarray(cs).rotate(rth, resample=Image.BICUBIC, expand=True, fillcolor=255))
                    cs[cs >= 246] = 255
                    cg = cs
                    pad_x = max(0, (cs.shape[1] - cw) // 2)
                    sb = _merge(_runs((cg < 225).sum(axis=1) >= 10), max(6, int(0.18 * hc)))
            loc = []
            for a, b in sb:
                xr = [x for x in _merge(_runs((cg[a:b] < 225).sum(axis=0) >= 3), int(0.8 * hc)) if (cg[a:b, x[0]:x[1]] < 225).sum() >= 8]
                if xr:
                    sx0, sx1 = max(0, xr[0][0] - pad_x), max(1, xr[-1][1] - pad_x)
                    loc.append([cy0 + a, cy0 + b, sx0, sx1, cs[a:b, xr[0][0]:xr[-1][1]], cg[a:b, xr[0][0]:xr[-1][1]]])
            if len(loc) >= 2:
                bx0, bx1 = min(x[2] for x in loc), max(x[3] for x in loc)
                if (bx1 - bx0) >= 0.72 * cw and bx0 > int(0.8 * hc) and (bx0 - (cw - bx1)) > int(0.8 * hc):
                    for x in loc:
                        x[2], x[3] = x[2] - bx0, x[3] - bx0
            p_items.extend(loc)
        rules = [i for i, x in enumerate(p_items) if (x[1] - x[0]) <= 3.0 * hc and bool(((x[5] < 205).sum(axis=1) >= 0.38 * cw).any())]
        if len(rules) >= 2:
            merged, i = [], 0
            while i < len(p_items):
                j = max([r for r in rules if r > i and (p_items[r][1] - p_items[i][0]) <= 20 * hc and not any(_is_q_start(p_items[k][5], hc) for k in range(i + 1, r + 1))], default=-1) if i in rules else -1
                if j > i:
                    ya, yb = p_items[i][0], p_items[j][1]
                    xr = _merge(_runs((g[ya:yb] < 225).sum(axis=0) >= 4), int(0.8 * hc)) or [(0, cw)]
                    merged.append([ya, yb, xr[0][0], xr[-1][1], sub[ya:yb, xr[0][0]:xr[-1][1]], g[ya:yb, xr[0][0]:xr[-1][1]]])
                    i = j + 1
                else:
                    merged.append(p_items[i])
                    i += 1
            p_items = merged
        for k, (ya, yb, sx0, sx1, sim, sg) in enumerate(p_items):
            sh, sw = sim.shape[:2]
            is_gr = sh >= 2.6 * hc or bool(((sg < 205).sum(axis=1) >= 0.38 * cw).any())
            is_ct = (not is_gr) and sh <= 1.8 * hc and sw < 0.78 * cw and sx0 >= 2.5 * hc and (cw - sx1) >= 2.5 * hc and abs(sx0 - (cw - sx1)) <= 0.14 * cw
            is_q = (not is_gr) and (not is_ct) and sx0 <= 3.5 * hc and _is_q_start(sg, hc)
            rg = (ya - p_items[k - 1][1]) if k > 0 else 10**6
            if is_gr:
                aligned = _align_vertical_rules(sim, clipped=True)
                sx0 -= (aligned.shape[1] - sim.shape[1]) // 2
                sim = aligned
            raw_strips.append({"im": sim, "dx0": sx0, "cw": cw, "rg": rg, "gr": is_gr, "ct": is_ct, "q": is_q, "p": p_idx})
    in_q = False
    for i, s in enumerate(raw_strips):
        is_ind = (not s["gr"]) and (not s["ct"]) and s["dx0"] >= 1.6 * hc and (s["cw"] - (s["dx0"] + s["im"].shape[1])) <= 1.3 * hc
        if s["q"]:
            in_q, s["gap"], s["role"] = True, (0 if i == 0 else gap_q), "q0"
        elif s["gr"] or s["ct"] or is_ind or s["rg"] >= int(0.82 * pitch):
            in_q = False
            s["gap"] = 0 if i == 0 else (gap_q if s["rg"] >= int(0.82 * pitch) else max(6, s["rg"]))
            s["role"] = "gr" if s["gr"] else ("ct" if s["ct"] else "txt")
        else:
            s["gap"] = 0 if i == 0 else (min(max(6, s["rg"]), int(0.44 * pitch)) if in_q else max(6, s["rg"]))
            s["role"] = "q" if in_q else "txt"
    units, i, n = [], 0, len(raw_strips)
    while i < n:
        if raw_strips[i]["role"] == "q0":
            j = i + 1
            while j < n and raw_strips[j]["role"] == "q":
                j += 1
            units.append(raw_strips[i:j])
            i = j
        elif i + 1 < n and raw_strips[i]["role"] == "ct" and raw_strips[i + 1]["role"] == "gr":
            u, j = [raw_strips[i], raw_strips[i + 1]], i + 2
            if j < n and raw_strips[j]["role"] in ("ct", "txt") and raw_strips[j]["rg"] <= int(0.65 * pitch) and raw_strips[j]["im"].shape[1] < 0.88 * raw_strips[j]["cw"]:
                u.append(raw_strips[j])
                j += 1
            units.append(u)
            i = j
        elif raw_strips[i]["role"] == "gr":
            u, j = [raw_strips[i]], i + 1
            if j < n and raw_strips[j]["role"] in ("ct", "txt") and raw_strips[j]["rg"] <= int(0.65 * pitch) and raw_strips[j]["im"].shape[1] < 0.88 * raw_strips[j]["cw"]:
                u.append(raw_strips[j])
                j += 1
            units.append(u)
            i = j
        else:
            units.append([raw_strips[i]])
            i += 1
    return units


def _write_pdf(pages, out_path):
    n = len(pages)
    kids = " ".join(f"{3 + 3 * i} 0 R" for i in range(n))
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode("ascii")]
    cs = b"q 595.28 0 0 841.89 0 0 cm /Im0 Do Q"
    for i, im in enumerate(pages):
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=94, subsampling=0)
        jpg = buf.getvalue()
        c_id, x_id = 4 + 3 * i, 5 + 3 * i
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595.28 841.89] /Resources << /XObject << /Im0 {x_id} 0 R >> >> /Contents {c_id} 0 R >>".encode("ascii"))
        objs.append(f"<< /Length {len(cs)} >>\nstream\n".encode("ascii") + cs + b"\nendstream")
        objs.append(f"<< /Type /XObject /Subtype /Image /Width {im.width} /Height {im.height} /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpg)} >>\nstream\n".encode("ascii") + jpg + b"\nendstream")
    out, offs = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), [0]
    for idx, body in enumerate(objs, 1):
        offs.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
    xp = len(out)
    out.extend(f"xref\n0 {len(offs)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offs[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {len(offs)} /Root 1 0 R >>\nstartxref\n{xp}\n%%EOF\n".encode("ascii"))
    with open(out_path, "wb") as f:
        f.write(out)


def solve(in_path, out_path):
    in_pdf = in_path if os.path.isfile(in_path) else os.path.join(
        in_path, "1200题题本错题集.pdf" if os.path.exists(os.path.join(in_path, "1200题题本错题集.pdf"))
        else sorted(f for f in os.listdir(in_path) if f.lower().endswith(".pdf") and not f.startswith("~$"))[0]
    )
    out_pdf = out_path if out_path.lower().endswith(".pdf") else os.path.join(out_path, os.path.basename(in_pdf))
    os.makedirs(os.path.dirname(os.path.abspath(out_pdf)), exist_ok=True)
    flat = []
    for u in _extract_units(_render_pages(in_pdf)):
        uh = sum(s["im"].shape[0] for s in u) + sum(s["gap"] for s in u[1:])
        flat.extend([[s] for s in u] if uh > H_USE and len(u) > 1 else [u])
    pg_units, cur, cur_h = [], [], 0
    for u in flat:
        for s in u:
            sh, sw = s["im"].shape[:2]
            if sw > W_MAX or sh > H_USE:
                k = min(W_MAX / max(sw, 1), H_USE / max(sh, 1))
                s["im"] = np.asarray(Image.fromarray(s["im"]).resize((max(1, int(sw * k)), max(1, int(sh * k))), Image.LANCZOS))
        uh = sum(s["im"].shape[0] for s in u) + sum(s["gap"] for s in u[1:])
        need = uh if not cur else (u[0]["gap"] + uh)
        if cur and cur_h + need > H_USE:
            pg_units.append(cur)
            cur, cur_h = [u], uh
        else:
            cur_h += need
            cur.append(u)
    if cur:
        pg_units.append(cur)
    if len(pg_units) >= 2 and len(pg_units[-2]) >= 2 and min(s["dx0"] for u in pg_units[-1] for s in u) > 75:
        mv = pg_units[-2][-1]
        mh = sum(s["im"].shape[0] for s in mv) + sum(s["gap"] for s in mv[1:]) + pg_units[-1][0][0]["gap"]
        lh = sum(s["im"].shape[0] for u in pg_units[-1] for s in u) + sum(s["gap"] for s in [x for u in pg_units[-1] for x in u][1:])
        if mh + lh <= H_USE:
            pg_units[-1].insert(0, pg_units[-2].pop())
    pages = []
    for pu in pg_units:
        canvas, y = np.full((H_A4, W_A4), 255, dtype=np.uint8), MARGIN
        for idx, s in enumerate([x for u in pu for x in u]):
            if idx > 0:
                y += s["gap"]
            sh, sw = s["im"].shape[:2]
            x = max(MARGIN, min(MARGIN + int(s["dx0"]), W_A4 - MARGIN - sw))
            canvas[y:y + sh, x:x + sw] = np.minimum(canvas[y:y + sh, x:x + sw], s["im"])
            y += sh
        pages.append(Image.fromarray(canvas))
    _write_pdf(pages, out_pdf)


if __name__ == "__main__":
    solve(sys.argv[1] if len(sys.argv) > 1 else "/workspace/input", sys.argv[2] if len(sys.argv) > 2 else "/workspace/output")
