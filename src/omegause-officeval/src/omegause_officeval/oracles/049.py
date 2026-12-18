"""Trace the source diagram into editable PowerPoint paths, markers and labels."""

import math
import os
import sys
from collections import defaultdict

import cv2
import numpy as np
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml import parse_xml
from pptx.util import Pt

EMU_CM = 360000
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


def emu(cm):
    return int(round(cm * EMU_CM))


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def mesh_paths(image):
    rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
    h, w = rgb.shape[:2]
    red, green, blue = rgb.transpose(2, 0, 1)
    mask = ((green - red > 29) & (green - blue > 29)).astype(np.uint8)
    mask[: int(0.06 * h)] = 0
    mask[int(0.81 * h) :] = 0
    mask[:, : int(0.071 * w)] = 0
    # Sensor symbols cover the lines underneath. Join the incident segments at each sensor.
    yellow = (red > 140) & (green > 125) & (blue < 115)
    azure = (blue > 140) & (red < 90) & (green < 155)
    count, _, stats, centers = cv2.connectedComponentsWithStats(
        (yellow | azure).astype("uint8")
    )
    for (x, y, bw, bh, area), ctr in zip(stats[1:], centers[1:]):
        if area < 18 or not 0.067 * h < ctr[1] < 0.74 * h:
            continue
        cx, cy = np.rint(ctr).astype(int)
        radius = max(bw, bh) // 2 + 3
        yy, xx = np.ogrid[-radius : radius + 1, -radius : radius + 1]
        disc = xx * xx + yy * yy
        window = mask[cy - radius : cy + radius + 1, cx - radius : cx + radius + 1]
        ring = (
            window.astype(bool) & (disc >= (radius - 2) ** 2) & (disc <= radius**2)
        ).astype("uint8")
        n, comp, st, rays = cv2.connectedComponentsWithStats(ring)
        for dx, dy in rays[1:]:
            cv2.line(
                mask,
                (cx, cy),
                (int(round(cx - radius + dx)), int(round(cy - radius + dy))),
                1,
                2,
            )
    # Zhang-Suen thinning on the original pixels.
    pix = np.pad(mask, 1)
    while True:
        changed = False
        for phase in (0, 1):
            n, ne, e, se, s, sw, wst, nw = (
                pix[:-2, 1:-1],
                pix[:-2, 2:],
                pix[1:-1, 2:],
                pix[2:, 2:],
                pix[2:, 1:-1],
                pix[2:, :-2],
                pix[1:-1, :-2],
                pix[:-2, :-2],
            )
            ring = [n, ne, e, se, s, sw, wst, nw]
            neighbors = sum(ring)
            trans = sum(
                ((a == 0) & (b == 1)).astype(np.uint8)
                for a, b in zip(ring, ring[1:] + ring[:1])
            )
            center = pix[1:-1, 1:-1]
            removable = (
                (center == 1) & (neighbors >= 2) & (neighbors <= 6) & (trans == 1)
            )
            if phase == 0:
                removable &= (n * e * s == 0) & (e * s * wst == 0)
            else:
                removable &= (n * e * wst == 0) & (n * s * wst == 0)
            if np.any(removable):
                center[removable] = 0
                changed = True
        if not changed:
            break
    skel = pix[1:-1, 1:-1]
    coords = set(zip(*map(list, np.nonzero(skel))))
    graph = {}
    for y, x in coords:
        adjacent = []
        for dy, dx in (
            (-1, 0),
            (1, 0),
            (0, -1),
            (0, 1),
            (-1, -1),
            (-1, 1),
            (1, -1),
            (1, 1),
        ):
            point = y + dy, x + dx
            if point not in coords:
                continue
            if dx and dy and ((y + dy, x) in coords or (y, x + dx) in coords):
                continue
            adjacent.append(point)
        graph[y, x] = adjacent
    junctions = {pt for pt, edges in graph.items() if len(edges) != 2}
    owner = {}
    centers = []
    for point in sorted(junctions):
        if point in owner:
            continue
        idx = len(centers)
        owner[point] = idx
        group = [point]
        for here in group:
            for neighbor in graph[here]:
                if neighbor in junctions and neighbor not in owner:
                    owner[neighbor] = idx
                    group.append(neighbor)
        j, i = np.mean(group, axis=0)
        centers.append([i, j])
    traced = set()
    paths = []
    for point, idx in owner.items():
        for nx in graph[point]:
            pair = tuple(sorted([point, nx]))
            if nx in owner or pair in traced:
                continue
            pts = [centers[idx]]
            prev, here = point, nx
            while here not in owner:
                traced.add(tuple(sorted([prev, here])))
                pts.append([here[1], here[0]])
                a, b = graph[here]
                prev, here = here, b if a == prev else a
            traced.add(tuple(sorted([prev, here])))
            pts.append(centers[owner[here]])
            if len(pts) < 9:
                continue
            poly = (
                cv2.approxPolyDP(np.asarray(pts, np.float32), 1.1, False)
                .reshape(-1, 2)
                .tolist()
            )
            if len(poly) >= 2:
                paths.append(poly)
    # Preserve long boundary arcs as single paths through nearly collinear junctions.
    # Endpoints at adjoining branches still meet the curved boundary.
    for direction in ("top", "bottom"):
        xy = np.asarray(list(coords))
        ext = {}
        for y, x in xy:
            if x not in ext or (y < ext[x] if direction == "top" else y > ext[x]):
                ext[x] = y
        candidates = []
        for i, pts in enumerate(paths):
            if len(pts) < 2:
                continue
            err = [abs(y - ext.get(int(round(x)), y)) for x, y in pts]
            if (
                np.median(err) < 4
                and abs(pts[0][0] - pts[-1][0]) > abs(pts[0][1] - pts[-1][1]) * 1.1
            ):
                candidates.append(i)
        ends = defaultdict(list)
        for i in candidates:
            for side in (0, -1):
                ends[tuple(paths[i][side])].append(i)
        remaining = set(candidates)
        joined = []
        while remaining:
            i = min(remaining)
            remaining.remove(i)
            chain = paths[i][:]
            for side in range(2):
                while True:
                    next_index = next(
                        (j for j in ends[tuple(chain[-1])] if j in remaining), None
                    )
                    if next_index is None:
                        break
                    remaining.remove(next_index)
                    edge = paths[next_index]
                    if edge[0] != chain[-1]:
                        edge = edge[::-1]
                    chain.extend(edge[1:])
                chain.reverse()
            if len(chain) > 1:
                joined.append(chain)
        paths = [pts for i, pts in enumerate(paths) if i not in candidates] + joined
    # Join stretches that follow the same horizontal mesh line across a junction.
    # The raster's anti-aliased crossings sometimes leave a few missing pixels.
    # Snap ends at these crossings before joining strokes into longer paths.
    anchors = []
    for points in paths:
        for side in (0, -1):
            end = np.array(points[side])
            nearby = [a for a in anchors if np.linalg.norm(np.array(a) - end) <= 6]
            if nearby:
                points[side] = min(
                    nearby, key=lambda a: np.linalg.norm(np.array(a) - end)
                )
            else:
                anchors.append(points[side])
    joins = {}
    for index, points in enumerate(paths):
        for side in (0, -1):
            joins.setdefault(tuple(points[side]), []).append(index)
    available = set(range(len(paths)))
    grouped = []
    for index in sorted(available):
        if index not in available:
            continue
        edge = paths[index]
        visited = {index}
        for side in (0, 1):
            while True:
                a = np.array(edge[-1])
                incoming = a - edge[-2]
                if abs(incoming[0]) < abs(incoming[1]):
                    break
                options = []
                for j in joins[tuple(a)]:
                    if j in visited or j not in available:
                        continue
                    candidate = (
                        paths[j] if np.array_equal(paths[j][0], a) else paths[j][::-1]
                    )
                    delta = np.array(candidate[1]) - a
                    cosine = np.dot(incoming, delta) / (
                        np.linalg.norm(incoming) * np.linalg.norm(delta)
                    )
                    if cosine > 0.89:
                        options.append((cosine, j, candidate))
                if not options:
                    break
                _, j, extra = max(options, key=lambda r: r[0])
                visited.add(j)
                edge = edge + extra[1:]
            edge = edge[::-1]
        if abs(edge[-1][0] - edge[0][0]) > w * 0.225 and len(visited) > 1:
            available.difference_update(visited)
            grouped.append(edge)
    return grouped + [paths[i] for i in sorted(available)]


def inspect_image(image):
    raw = np.asarray(image.convert("RGB"), dtype=np.int16)
    h, w = raw.shape[:2]
    r, g, b = raw.transpose(2, 0, 1)
    green = (r + 60 < g) & (b + 60 < g)
    blue = (b > 140) & (r < 90) & (g < 155)
    yellow = (r > 140) & (g > 125) & (b < 115)

    def color(mask):
        values, counts = np.unique(raw[mask], axis=0, return_counts=True)
        return tuple(int(v) for v in values[np.argmax(counts)])

    def centers(mask):
        count, _, stats, cent = cv2.connectedComponentsWithStats(mask.astype("uint8"))
        return sorted(
            (float(x), float(y))
            for (x, y), (_, _, a, b, area) in zip(cent[1:], stats[1:])
            if area > 24 and 4 < a < 22 and 4 < b < 22 and y < 0.78 * h
        )

    bpts = centers(blue)
    yellow_pts = centers(yellow)
    return (
        color(green),
        color(blue),
        color(yellow),
        bpts,
        [p for p in yellow_pts if p[1] < h * 0.42],
        [p for p in yellow_pts if p[1] > h * 0.52],
    )


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    img_path = os.path.join(in_dir, "Image 1.png")
    if not os.path.isfile(img_path) and os.path.isdir(in_dir):
        imgs = [
            os.path.join(in_dir, f)
            for f in sorted(os.listdir(in_dir))
            if f.lower().endswith((".png", ".jpg", ".jpeg"))
        ]
        if imgs:
            img_path = imgs[0]

    with Image.open(img_path) as source:
        iw, ih = source.size
        dpi = source.info.get("dpi", (96, 96))
        pw, ph = iw * 2.54 / dpi[0], ih * 2.54 / dpi[1]
        g_rgb, b_rgb, y_rgb, det_b, det_ku, det_ad = inspect_image(source)
        paths = mesh_paths(source)
    if (len(det_b), len(det_ku), len(det_ad)) != (11, 8, 11):
        raise ValueError("The source sensor markers could not be resolved")
    det_b, det_ku, det_ad = (
        [(x * pw / iw, y * ph / ih) for x, y in group]
        for group in (det_b, det_ku, det_ad)
    )
    prs = Presentation()
    prs.slide_width, prs.slide_height = emu(pw), emu(ph)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    for sp in list(slide.shapes):
        sp._element.getparent().remove(sp._element)
    sp_tree = slide.shapes._spTree
    sid = [1000]

    def next_id():
        sid[0] += 1
        return sid[0]

    def add_line(x0, y0, w, h, rgb, pt=1.0, dash=None):
        hx = "%02X%02X%02X" % rgb
        d_xml = '<a:prstDash val="%s"/>' % dash if dash else ""
        sp_tree.append(
            parse_xml(
                f'<p:cxnSp xmlns:p="{P_NS}" xmlns:a="{A_NS}"><p:nvCxnSpPr>'
                f'<p:cNvPr id="{next_id()}" name="Ln"/><p:cNvCxnSpPr/><p:nvPr/></p:nvCxnSpPr>'
                f'<p:spPr><a:xfrm><a:off x="{emu(x0)}" y="{emu(y0)}"/><a:ext cx="{emu(w)}" cy="{emu(h)}"/></a:xfrm>'
                f'<a:prstGeom prst="line"><a:avLst/></a:prstGeom><a:ln w="{int(round(pt * 12700))}">'
                f'<a:solidFill><a:srgbClr val="{hx}"/></a:solidFill>{d_xml}</a:ln></p:spPr></p:cxnSp>'
            )
        )

    def add_curve(pts_e, bow_cm=0.14):
        xlo, xhi = emu(0.072 * pw), emu(0.985 * pw)
        ylo, yhi = emu(0.082 * ph), emu(0.880 * ph)
        segs, all_p = [], [pts_e[0]]
        if len(pts_e) == 2:
            (x0, y0), (x1, y1) = pts_e
            dx, dy = x1 - x0, y1 - y0
            ln = math.hypot(dx, dy) or 1.0
            bx, by = -dy / ln * emu(bow_cm), dx / ln * emu(bow_cm)
            c1 = [
                int(clamp(x0 + dx / 3.0 + bx, xlo, xhi)),
                int(clamp(y0 + dy / 3.0 + by, ylo, yhi)),
            ]
            c2 = [
                int(clamp(x0 + 2 * dx / 3.0 + bx, xlo, xhi)),
                int(clamp(y0 + 2 * dy / 3.0 + by, ylo, yhi)),
            ]
            segs.append((c1, c2, list(pts_e[1])))
            all_p.extend([c1, c2, list(pts_e[1])])
        else:
            ext = [pts_e[0]] + list(pts_e) + [pts_e[-1]]
            for m in range(len(pts_e) - 1):
                p0, p1, p2, p3 = ext[m], ext[m + 1], ext[m + 2], ext[m + 3]
                c1 = [
                    int(clamp(p1[0] + (p2[0] - p0[0]) / 6.0, xlo, xhi)),
                    int(clamp(p1[1] + (p2[1] - p0[1]) / 6.0, ylo, yhi)),
                ]
                c2 = [
                    int(clamp(p2[0] - (p3[0] - p1[0]) / 6.0, xlo, xhi)),
                    int(clamp(p2[1] - (p3[1] - p1[1]) / 6.0, ylo, yhi)),
                ]
                segs.append((c1, c2, list(p2)))
                all_p.extend([c1, c2, list(p2)])
        bx0, bx1 = min(p[0] for p in all_p), max(p[0] for p in all_p)
        by0, by1 = min(p[1] for p in all_p), max(p[1] for p in all_p)
        cx, cy = max(bx1 - bx0, emu(0.09)), max(by1 - by0, emu(0.09))
        bez = "".join(
            f'<a:cubicBezTo><a:pt x="{c1[0] - bx0}" y="{c1[1] - by0}"/>'
            f'<a:pt x="{c2[0] - bx0}" y="{c2[1] - by0}"/><a:pt x="{pe[0] - bx0}" y="{pe[1] - by0}"/></a:cubicBezTo>'
            for c1, c2, pe in segs
        )
        ghx = "%02X%02X%02X" % g_rgb
        sp_tree.append(
            parse_xml(
                f'<p:sp xmlns:p="{P_NS}" xmlns:a="{A_NS}"><p:nvSpPr>'
                f'<p:cNvPr id="{next_id()}" name="Mesh"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
                f'<p:spPr><a:xfrm><a:off x="{bx0}" y="{by0}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
                f'<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="l" t="t" r="r" b="b"/>'
                f'<a:pathLst><a:path w="{cx}" h="{cy}"><a:moveTo><a:pt x="{pts_e[0][0] - bx0}" y="{pts_e[0][1] - by0}"/></a:moveTo>'
                f"{bez}</a:path></a:pathLst></a:custGeom><a:noFill/>"
                f'<a:ln w="12700"><a:solidFill><a:srgbClr val="{ghx}"/></a:solidFill></a:ln></p:spPr></p:sp>'
            )
        )

    def add_txt(
        x,
        y,
        w,
        h,
        text,
        pt,
        bold=False,
        rgb=(25, 25, 25),
        align=PP_ALIGN.LEFT,
        vert=False,
    ):
        tb = slide.shapes.add_textbox(emu(x), emu(y), emu(w), emu(h))
        tb.shadow.inherit = False
        tf = tb.text_frame
        tf.word_wrap, tf.auto_size = False, MSO_AUTO_SIZE.NONE
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        if vert:
            tb._element.txBody.bodyPr.set("vert", "vert270")
        p = tf.paragraphs[0]
        p.alignment = align
        r = p.add_run()
        r.text, r.font.name, r.font.size, r.font.bold = text, "Arial", Pt(int(pt)), bold
        r.font.color.rgb = RGBColor(*rgb)

    def add_dot(cx, cy, fill_rgb, ln_rgb, d=0.32):
        sh = slide.shapes.add_shape(
            MSO_SHAPE.OVAL, emu(cx - d / 2), emu(cy - d / 2), emu(d), emu(d)
        )
        sh.shadow.inherit = False
        sh.fill.solid()
        sh.fill.fore_color.rgb = RGBColor(*fill_rgb)
        sh.line.color.rgb = RGBColor(*ln_rgb)
        sh.line.width = Pt(0.75)

    # 1. Dashed centerlines
    ax_x, ax_y0, ax_y1, ax_w = 0.070 * pw, 0.018 * ph, 0.932 * ph, 0.910 * pw
    add_line(ax_x, 0.498 * ph, ax_w, 0.0, (150, 150, 150), 1.0, "dash")
    add_line(0.530 * pw, 0.085 * ph, 0.0, 0.850 * ph, (150, 150, 150), 1.0, "dash")

    for path in paths:
        add_curve([(emu(x * pw / iw), emu(y * ph / ih)) for x, y in path], 0.0)

    # 3. Solid axes, tick marks, titles, and tick labels
    add_line(ax_x, ax_y0, 0.0, ax_y1 - ax_y0, (30, 30, 30), 1.0)
    add_line(ax_x, ax_y1, ax_w, 0.0, (30, 30, 30), 1.0)
    add_txt(
        0.078 * pw,
        0.012 * ph,
        19.0,
        0.9,
        "RIVERDALE TUNNEL – SECTION 7 MONITORING LAYOUT",
        16,
        True,
    )
    add_txt(
        0.078 * pw,
        0.039 * ph,
        10.5,
        0.8,
        "Displacement Sensors (mm)",
        15,
        False,
        (45, 45, 45),
    )
    add_txt(
        0.005 * pw,
        0.380 * ph,
        0.9,
        6.5,
        "Vertical Position (m)",
        15,
        False,
        (25, 25, 25),
        PP_ALIGN.CENTER,
        True,
    )
    add_txt(
        0.435 * pw,
        0.968 * ph,
        6.5,
        0.75,
        "Lateral Position (m)",
        15,
        False,
        (25, 25, 25),
        PP_ALIGN.CENTER,
    )

    y_ticks = [
        ("+0.025", 0.085),
        ("+0.015", 0.231),
        ("+0.005", 0.378),
        ("0", 0.498),
        ("-0.005", 0.622),
        ("-0.015", 0.765),
        ("-0.025", 0.923),
    ]
    for label, fraction in y_ticks:
        ty = fraction * ph
        add_line(ax_x - 0.22, ty, 0.37, 0.0, (30, 30, 30), 1.0)
        add_txt(
            0.012 * pw,
            ty - 0.31,
            0.048 * pw,
            0.64,
            label,
            14,
            False,
            (30, 30, 30),
            PP_ALIGN.RIGHT,
        )

    for label, tick, center in [
        ("-0.020", 0.070, 0.090),
        ("-0.010", 0.290, 0.290),
        ("0", 0.530, 0.530),
        ("+0.010", 0.758, 0.758),
        ("+0.020", 0.981, 0.965),
    ]:
        add_line(tick * pw, ax_y1 - 0.18, 0.0, 0.41, (30, 30, 30), 1.0)
        add_txt(
            center * pw - 1.0,
            0.942 * ph,
            2.0,
            0.60,
            label,
            14,
            False,
            (30, 30, 30),
            PP_ALIGN.CENTER,
        )

    # 4. Sensors and sensor ID labels
    b_labs = [
        "B114",
        "B116",
        "B117",
        "B119",
        "B118",
        "B121",
        "B120",
        "B123",
        "B122",
        "B125",
        "B124",
    ]
    for idx, ((cx, cy), lab) in enumerate(zip(det_b, b_labs)):
        add_dot(cx, cy, b_rgb, (20, 60, 130))
        above = lab in {"B117", "B119", "B121", "B123", "B125"}
        add_txt(
            cx - 0.58,
            cy - 0.82 if above else cy + 0.14,
            1.16,
            0.58,
            lab,
            13,
            False,
            (20, 20, 20),
            PP_ALIGN.CENTER,
        )

    k_labs = ["K908", "K903", "K899", "K651", "K657", "K663", "K670", "K679"]
    for (cx, cy), lab in zip(det_ku, k_labs):
        add_dot(cx, cy, y_rgb, (120, 95, 15))
        add_txt(cx - 0.05, cy + 0.14, 1.12, 0.56, lab, 13)

    a_labs = [
        "A201",
        "A203",
        "A205",
        "A207",
        "A209",
        "A211",
        "A301",
        "A303",
        "A301",
        "A308",
        "A314",
    ]
    for i, ((cx, cy), lab) in enumerate(zip(det_ad, a_labs)):
        add_dot(cx, cy, y_rgb, (120, 95, 15))
        dx, dy = (0.30, -0.52) if i < 5 else (0.10, 0.12)
        add_txt(cx + dx, cy + dy, 1.16, 0.56, lab, 13)

    # 5. Bottom-left displacement scale box and bottom-right legend box
    for bx, by, bw, bh in (
        (0.085 * pw, 0.819 * ph, 4.5, 2.55),
        (0.790 * pw, 0.819 * ph, 6.8, 1.95),
    ):
        rr = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, emu(bx), emu(by), emu(bw), emu(bh)
        )
        rr.shadow.inherit = False
        rr.adjustments[0] = 0.10
        rr.fill.solid()
        rr.fill.fore_color.rgb = RGBColor(255, 255, 255)
        rr.line.color.rgb = RGBColor(110, 110, 110)
        rr.line.width = Pt(0.75)

    for shp_t, ax, ay, aw, ah in (
        (MSO_SHAPE.UP_ARROW, 0.096 * pw, 0.838 * ph, 0.22, 0.75),
        (MSO_SHAPE.RIGHT_ARROW, 0.102 * pw, 0.858 * ph, 0.75, 0.22),
    ):
        ar = slide.shapes.add_shape(shp_t, emu(ax), emu(ay), emu(aw), emu(ah))
        ar.shadow.inherit = False
        ar.fill.solid()
        ar.fill.fore_color.rgb = RGBColor(*g_rgb)
        ar.line.fill.background()

    add_txt(0.092 * pw, 0.828 * ph, 1.8, 0.45, "Y (Up)", 9)
    add_txt(0.124 * pw, 0.850 * ph, 2.0, 0.45, "X (Right)", 9)
    add_txt(0.089 * pw, 0.885 * ph, 4.2, 0.45, "Displacement Scale: 1 mm", 9)

    add_dot(0.806 * pw, 0.840 * ph, b_rgb, (20, 60, 130))
    add_dot(0.806 * pw, 0.866 * ph, y_rgb, (120, 95, 15))
    add_txt(0.816 * pw, 0.829 * ph, 5.4, 0.48, "Crown/Centerline Sensors", 10)
    add_txt(0.816 * pw, 0.856 * ph, 5.7, 0.48, "Upper/Lower Boundary Sensors", 10)

    for effect in slide._element.xpath(".//a:effectRef"):
        effect.set("idx", "0")
    prs.save(os.path.join(out_dir, "Image 1.pptx"))


if __name__ == "__main__":
    main()
