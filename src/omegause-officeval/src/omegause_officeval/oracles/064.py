"""Place the twelve supplied photos in slide order and add light-blue title borders."""

import math
import os
import sys
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Pt

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
EMU_CM = 360000
EMU_PT = 12700


def _body_metrics(shape):
    tx = shape._element.find(f"{{{NS_P}}}txBody")
    bpr = tx.find(f"{{{NS_A}}}bodyPr") if tx is not None else None
    get_ins = lambda k, d: int(bpr.get(k)) if (bpr is not None and bpr.get(k) is not None) else d
    l_ins, t_ins = get_ins("lIns", 91440), get_ins("tIns", 45720)
    r_ins, b_ins = get_ins("rIns", 91440), get_ins("bIns", 45720)

    sz_pt, spc_pct, spc_pts = 12.2, None, None
    paras = tx.findall(f"{{{NS_A}}}p") if tx is not None else []
    for p in paras:
        for r in p.findall(f"{{{NS_A}}}r"):
            rpr = r.find(f"{{{NS_A}}}rPr")
            if rpr is not None and rpr.get("sz"):
                sz_pt = max(sz_pt, int(rpr.get("sz")) / 100.0)
        ppr = p.find(f"{{{NS_A}}}pPr")
        ln_spc = ppr.find(f"{{{NS_A}}}lnSpc") if ppr is not None else None
        if ln_spc is not None:
            pct = ln_spc.find(f"{{{NS_A}}}spcPct")
            if pct is not None and pct.get("val"):
                spc_pct = int(pct.get("val")) / 1000.0
            pts = ln_spc.find(f"{{{NS_A}}}spcPts")
            if pts is not None and pts.get("val"):
                spc_pts = int(pts.get("val")) / 100.0

    per_char = sz_pt * EMU_PT
    cpl = max(1.0, max(1, shape.width - l_ins - r_ins) / per_char)
    lines = 0
    for p in paras:
        txt = "".join((n.text or "") for n in p.iter(f"{{{NS_A}}}t"))
        units = sum(0.5 if ord(c) < 0x2E80 else 1.0 for c in txt if c not in "\r\n")
        lines += max(1, math.ceil(units / cpl)) if units else 1
    factor = 1.5 if spc_pct is None else max(1.0, 1.5 * spc_pct / 100.0)
    est_h = lines * per_char * factor
    if spc_pts is not None:
        est_h = max(est_h, lines * spc_pts * EMU_PT * 1.15)
    return t_ins, b_ins, int(math.ceil(est_h))


def _locate_card_roles(slide, mid_x, title_text, badges, heads):
    roles = {}
    for sh in slide.shapes:
        txt = (sh.text if sh.has_text_frame else "").strip()
        side = "L" if (sh.left + sh.width // 2) < mid_x else "R"
        if txt == title_text:
            roles["title"] = sh
        elif txt in badges:
            roles["badge" + side] = sh
        elif txt in heads:
            roles["head" + side] = sh
        elif not txt and sh.width > 5000000 and sh.height > 4000000:
            roles["card" + side] = sh
        elif not txt and sh.height < 10000 and abs(sh.width - 4809744) < 50000 and sh.top > 5000000:
            roles["line" + side] = sh
        elif len(txt) > 20 and abs(sh.width - 4809744) < 50000:
            roles["body" + side] = sh
    return roles


def _style_title(shape):
    txt = shape.text_frame.text.strip()
    units = sum(0.5 if ord(c) < 0x2E80 else 1.0 for c in txt)
    pad = 91440  # 0.254 cm left/right padding
    tf = shape.text_frame
    tf.margin_left, tf.margin_right = pad, pad
    tf.margin_top, tf.margin_bottom = 0, 0
    tf.word_wrap = False
    shape.width = int(round(units * 24.0 * EMU_PT + 2 * pad))
    shape.line.color.rgb = RGBColor(0x87, 0xCE, 0xFA)
    shape.line.width = Pt(1.0)


def _add_cropped_pic(slide, img_path, left, top, width, height):
    l, t, w, h = int(left), int(top), int(width), int(height)
    pic = slide.shapes.add_picture(img_path, l, t, w, h)
    iw, ih = pic.image.size
    img_ar, box_ar = iw / float(ih), w / float(h)
    if box_ar > img_ar:
        crop = (1.0 - img_ar / box_ar) / 2.0
        pic.crop_top = crop
        pic.crop_bottom = crop
    elif box_ar < img_ar:
        crop = (1.0 - box_ar / img_ar) / 2.0
        pic.crop_left = crop
        pic.crop_right = crop
    pic.left, pic.top, pic.width, pic.height = l, t, w, h


def _prepare_vertical_band(roles, block_h):
    tl, bl, hl = _body_metrics(roles["bodyL"])
    tr, br, hr = _body_metrics(roles["bodyR"])
    text_b = max(roles["bodyL"].top + tl + hl, roles["bodyR"].top + tr + hr)
    line_y = min(roles["lineL"].top, roles["lineR"].top)
    min_pad = int(0.18 * EMU_CM)
    if line_y - text_b < block_h + 2 * min_pad:
        need = (block_h + 2 * min_pad) - (line_y - text_b)
        cap = min(roles["badgeL"].top - roles["cardL"].top,
                  roles["badgeR"].top - roles["cardR"].top) - int(0.22 * EMU_CM)
        shift = max(0, min(need, cap))
        for k in ("badgeL", "headL", "bodyL", "badgeR", "headR", "bodyR"):
            roles[k].top = int(roles[k].top - shift)
        text_b -= shift
    roles["bodyL"].height = int(tl + hl + bl)
    roles["bodyR"].height = int(tr + hr + br)
    return text_b, line_y


def solve(in_dir="/workspace/input", out_dir="/workspace/output"):
    prs = Presentation(os.path.join(in_dir, "核心技术.pptx"))
    photos = [os.path.join(in_dir, f"{i}.png") for i in range(1, 13)]
    mid_x = prs.slide_width // 2
    gap = int(0.26 * EMU_CM)  # 93600 EMU (0.26 cm uniform inter-photo gap)

    # Slide 1: "上一大下两小" per card (photos 1-3 on left, 4-6 on right)
    s1 = prs.slides[0]
    r1 = _locate_card_roles(s1, mid_x, "高效动力链方案",
                            ("MODULE A", "MODULE B"), ("智能变速总成", "高强复合半轴"))
    _style_title(r1["title"])
    big_h1, small_h1 = int(2.96 * EMU_CM), int(2.78 * EMU_CM)
    text_b1, line_y1 = _prepare_vertical_band(r1, big_h1 + gap + small_h1)
    if line_y1 - text_b1 < big_h1 + gap + small_h1 + int(0.30 * EMU_CM):
        big_h1, small_h1 = int(2.88 * EMU_CM), int(2.68 * EMU_CM)
    y1 = text_b1 + (line_y1 - text_b1 - (big_h1 + gap + small_h1)) // 2
    for side, idxs in (("L", (0, 1, 2)), ("R", (3, 4, 5))):
        x0, w = r1["head" + side].left, r1["head" + side].width
        sw = (w - gap) // 2
        _add_cropped_pic(s1, photos[idxs[0]], x0, y1, w, big_h1)
        _add_cropped_pic(s1, photos[idxs[1]], x0, y1 + big_h1 + gap, sw, small_h1)
        _add_cropped_pic(s1, photos[idxs[2]], x0 + sw + gap, y1 + big_h1 + gap, w - gap - sw, small_h1)

    # Slide 2: "左二小右一大" per card (photos 7-9 on left, 10-12 on right)
    s2 = prs.slides[1]
    r2 = _locate_card_roles(s2, mid_x, "整车性能协同优化",
                            ("AERO", "COCKPIT"), ("尾部导流组件", "座舱轻量布局"))
    _style_title(r2["title"])
    sw2, sh2 = int(5.18 * EMU_CM), int(2.98 * EMU_CM)
    bh2 = 2 * sh2 + gap
    text_b2, line_y2 = _prepare_vertical_band(r2, bh2)
    y2 = text_b2 + (line_y2 - text_b2 - bh2) // 2
    for side, idxs in (("L", (6, 7, 8)), ("R", (9, 10, 11))):
        x0, w = r2["head" + side].left, r2["head" + side].width
        bw2 = w - sw2 - gap
        _add_cropped_pic(s2, photos[idxs[0]], x0, y2, sw2, sh2)
        _add_cropped_pic(s2, photos[idxs[1]], x0, y2 + sh2 + gap, sw2, sh2)
        _add_cropped_pic(s2, photos[idxs[2]], x0 + sw2 + gap, y2, bw2, bh2)

    out_path = out_dir if out_dir.lower().endswith(".pptx") else os.path.join(out_dir, "核心技术.pptx")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    # The released template has empty core properties. Restore the title in its public rubric.
    prs.core_properties.title = "高效移动平台技术方案"
    prs.save(out_path)


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
