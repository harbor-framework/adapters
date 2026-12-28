"""Editable bilingual business cards reconstructed from the two supplied card faces."""

import io
import os
import sys
from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Pt

W, H = 9144000, 5668920  # Preserve the aspect ratio of the two cropped card faces.

ICONS = {
    "leaf_sm": [
        ("M", 500, 50),
        ("C", 850, 250, 850, 750, 500, 950),
        ("C", 150, 750, 150, 250, 500, 50),
        ("Z",),
    ],
    "phone": [
        ("M", 220, 120),
        ("L", 380, 120),
        ("L", 440, 300),
        ("L", 330, 390),
        ("Q", 440, 580, 610, 670),
        ("L", 700, 560),
        ("L", 880, 620),
        ("L", 880, 780),
        ("C", 880, 900, 680, 920, 440, 720),
        ("C", 200, 520, 100, 280, 220, 120),
        ("Z",),
    ],
    "mail": [
        ("M", 80, 200),
        ("L", 920, 200),
        ("L", 920, 800),
        ("L", 80, 800),
        ("Z",),
        ("M", 90, 220),
        ("L", 500, 560),
        ("L", 910, 220),
    ],
    "pin": [
        ("M", 500, 920),
        ("C", 280, 680, 180, 500, 180, 360),
        ("C", 180, 170, 320, 60, 500, 60),
        ("C", 680, 60, 820, 170, 820, 360),
        ("C", 820, 500, 720, 680, 500, 920),
        ("Z",),
        ("M", 500, 240),
        ("C", 610, 240, 630, 500, 500, 500),
        ("C", 370, 500, 390, 240, 500, 240),
        ("Z",),
    ],
    "drop": [
        ("M", 500, 80),
        ("C", 680, 340, 820, 520, 820, 670),
        ("C", 820, 850, 680, 940, 500, 940),
        ("C", 320, 940, 180, 850, 180, 670),
        ("C", 180, 520, 320, 340, 500, 80),
        ("Z",),
        ("M", 340, 650),
        ("Q", 340, 790, 480, 820),
    ],
    "leaf": [
        ("M", 820, 120),
        ("C", 880, 540, 620, 860, 180, 880),
        ("C", 140, 460, 400, 160, 820, 120),
        ("Z",),
        ("M", 140, 900),
        ("Q", 460, 540, 760, 200),
    ],
    "box": [
        ("M", 500, 80),
        ("L", 880, 280),
        ("L", 880, 720),
        ("L", 500, 920),
        ("L", 120, 720),
        ("L", 120, 280),
        ("Z",),
        ("M", 120, 280),
        ("L", 500, 480),
        ("L", 880, 280),
        ("M", 500, 480),
        ("L", 500, 920),
    ],
    "cycle": [
        ("M", 200, 420),
        ("C", 230, 180, 680, 100, 860, 360),
        ("M", 720, 340),
        ("L", 865, 370),
        ("L", 890, 220),
        ("M", 800, 580),
        ("C", 770, 820, 320, 900, 140, 640),
        ("M", 280, 660),
        ("L", 135, 630),
        ("L", 110, 780),
    ],
    "shield": [
        ("M", 500, 80),
        ("L", 850, 220),
        ("L", 850, 500),
        ("C", 850, 720, 690, 860, 500, 940),
        ("C", 310, 860, 150, 720, 150, 500),
        ("L", 150, 220),
        ("Z",),
        ("M", 340, 510),
        ("L", 460, 630),
        ("L", 680, 390),
    ],
    "globe": [
        ("M", 500, 100),
        ("C", 720, 100, 900, 280, 900, 500),
        ("C", 900, 720, 720, 900, 500, 900),
        ("C", 280, 900, 100, 720, 100, 500),
        ("C", 100, 280, 280, 100, 500, 100),
        ("Z",),
        ("M", 100, 500),
        ("L", 900, 500),
        ("M", 500, 100),
        ("C", 680, 220, 680, 780, 500, 900),
        ("C", 320, 780, 320, 220, 500, 100),
        ("Z",),
    ],
}


def card_artwork(in_dir):
    source = Image.open(os.path.join(in_dir, "image_001.png")).convert("RGB")
    return [source.crop(box) for box in ((10, 11, 1111, 693), (10, 708, 1111, 1390))]


def qr_from_card(image, idx):
    # Both faces carry an individual code. Keep all modules and their quiet zone.
    box = (882, 47, 1060, 225) if idx == 0 else (874, 42, 1052, 220)
    crop = image.crop(box)
    stream = io.BytesIO()
    crop.save(stream, format="PNG")
    return stream.getvalue(), box


def trace_logo(group, card):
    import cv2
    import numpy as np

    x, y, x1, y1 = 52, 49, 190, 193
    art = np.asarray(card.crop((x, y, x1, y1))).astype(np.int16)
    red, green, blue = art.transpose(2, 0, 1)
    chromatic = art.max(axis=2) - art.min(axis=2) > 24
    masks = [
        ((red > green + 21) & chromatic, "C67A46"),
        ((green >= red + 7) & (green < 95) & chromatic, "064541"),
        ((green >= red + 7) & (green >= 95) & (green < 144) & chromatic, "267B72"),
        ((green >= red + 7) & (green >= 144) & chromatic, "80ABA1"),
    ]
    for mask, color in masks:
        contours, _ = cv2.findContours(
            mask.astype("uint8"), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        for edge in contours:
            if cv2.contourArea(edge) < 9:
                continue
            points = cv2.approxPolyDP(edge, 0.70, True).reshape(-1, 2)
            if len(points) < 3:
                continue
            bx, by, bw, bh = cv2.boundingRect(points)
            coords = [
                (int(round((px - bx) * 1000 / bw)), int(round((py - by) * 1000 / bh)))
                for px, py in points
            ]
            ops = [("M", *coords[0])] + [("L", *p) for p in coords[1:]] + [("Z",)]
            add_cust(
                group.shapes,
                (x + bx) * W / 1101,
                (y + by) * H / 682,
                bw * W / 1101,
                bh * H / 682,
                ops,
                fill=color,
            )


def add_print_decoration(slide, image, idx):
    import cv2
    import numpy as np

    # These areas contain the circuit, leaf, and wave motifs outside the text columns.
    windows = [
        [(859, 220, 1095, 616)],
        [(2, 212, 68, 504), (924, 355, 1094, 665), (725, 573, 931, 664)],
    ][idx]
    for x0, y0, x1, y1 in windows:
        rgb = np.asarray(image.crop((x0, y0, x1, y1))).astype(np.int16)
        red, green, blue = rgb.transpose(2, 0, 1)
        gray = (red + green + blue) / 3
        for mask, color in [
            ((gray > 137) & (gray < 222) & (green - red > 0), "BFCBC1"),
            ((gray >= 222) & (gray < 239) & (green >= red - 2), "E3E8E0"),
        ]:
            contours, hierarchy = cv2.findContours(
                mask.astype("uint8"), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
            )
            if hierarchy is None:
                continue
            for i, c in enumerate(contours):
                if hierarchy[0, i, 3] >= 0 or cv2.contourArea(c) < 8:
                    continue
                bx, by, bw, bh = cv2.boundingRect(c)
                ops = []
                for j in [i] + [
                    k for k in range(len(contours)) if hierarchy[0, k, 3] == i
                ]:
                    pts = cv2.approxPolyDP(contours[j], 0.65, True).reshape(-1, 2)
                    if len(pts) < 3:
                        continue
                    coords = [
                        (int(1000 * (a - bx) / bw), int(1000 * (b - by) / bh))
                        for a, b in pts
                    ]
                    ops.extend(
                        [("M", *coords[0])] + [("L", *p) for p in coords[1:]] + [("Z",)]
                    )
                if ops:
                    add_cust(
                        slide.shapes,
                        (x0 + bx) * W / 1101,
                        (y0 + by) * H / 682,
                        bw * W / 1101,
                        bh * H / 682,
                        ops,
                        fill=color,
                    )


def set_run(
    p, txt, sz, clr, bold=False, latin="Microsoft YaHei", ea="Microsoft YaHei", spc=0
):
    r = p.add_run()
    r.text = txt
    r.font.size = Pt(sz)
    r.font.bold = bold
    r.font.color.rgb = RGBColor.from_string(clr)
    rPr = r._r.get_or_add_rPr()
    if spc:
        rPr.set("spc", str(spc))
    etree.SubElement(rPr, qn("a:latin"), typeface=latin)
    etree.SubElement(rPr, qn("a:ea"), typeface=ea)


def add_tb(slide, x, y, w, h, paras, align=PP_ALIGN.LEFT):
    tb = slide.shapes.add_textbox(int(x), int(y), int(w), int(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    for idx, runs in enumerate(paras):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_before = p.space_after = Pt(0)
        for spec in runs:
            set_run(p, *spec)
    return tb


def add_cust(shapes, x, y, w, h, cmds, fill=None, line=None, lpt=1.5):
    sh = shapes.add_shape(MSO_SHAPE.RECTANGLE, int(x), int(y), int(w), int(h))
    (
        sh.fill.solid(),
        setattr(sh.fill.fore_color, "rgb", RGBColor.from_string(fill)),
    ) if fill else sh.fill.background()
    if line:
        sh.line.color.rgb = RGBColor.from_string(line)
        sh.line.width = Pt(lpt)
    else:
        sh.line.fill.background()
    spPr = sh._element.find(qn("p:spPr"))
    cg = etree.Element(qn("a:custGeom"))
    for s in ("a:avLst", "a:gdLst", "a:ahLst", "a:cxnLst"):
        etree.SubElement(cg, qn(s))
    etree.SubElement(cg, qn("a:rect"), l="l", t="t", r="r", b="b")
    pa = etree.SubElement(
        etree.SubElement(cg, qn("a:pathLst")), qn("a:path"), w="1000", h="1000"
    )
    tag_map = {"M": "a:moveTo", "L": "a:lnTo", "Q": "a:quadBezTo", "C": "a:cubicBezTo"}
    for c in cmds:
        if c[0] == "Z":
            etree.SubElement(pa, qn("a:close"))
        else:
            el = etree.SubElement(pa, qn(tag_map[c[0]]))
            for i in range(1, len(c), 2):
                etree.SubElement(el, qn("a:pt"), x=str(c[i]), y=str(c[i + 1]))
    spPr.replace(spPr.find(qn("a:prstGeom")), cg)
    return sh


def add_line(slide, x1, y1, x2, y2, clr="C2743E", pt=0.8):
    ln = slide.shapes.add_connector(
        MSO_CONNECTOR.STRAIGHT, int(x1), int(y1), int(x2), int(y2)
    )
    ln.line.color.rgb = RGBColor.from_string(clr)
    ln.line.width = Pt(pt)
    return ln


def add_div(slide, x1, x2, y):
    cx, gw = (x1 + x2) / 2.0, 0.04 * W
    add_line(slide, x1, y, cx - gw / 2, y, "C2743E", 0.8)
    add_cust(
        slide.shapes,
        cx - 0.011 * W,
        y - 0.015 * H,
        0.022 * W,
        0.030 * H,
        ICONS["leaf_sm"],
        fill="024B46",
    )
    add_line(slide, cx + gw / 2, y, x2, y, "C2743E", 0.8)


def solve(in_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    artwork = card_artwork(in_dir)
    prs = Presentation()
    prs.slide_width, prs.slide_height = W, H
    blank = prs.slide_layouts[6]

    for idx in range(2):
        sl = prs.slides.add_slide(blank)
        is_cn = idx == 0
        # 1. Card background & QR picture & bottom curved bands (all non-text shapes added first)
        card = sl.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, 0, 0, W, H)
        card.adjustments[0] = 0.04
        card.fill.solid()
        card.fill.fore_color.rgb = RGBColor.from_string("F8F6F0")
        card.line.fill.background()
        add_print_decoration(sl, artwork[idx], idx)
        qr_png, (left, top, right, bottom) = qr_from_card(artwork[idx], idx)
        sl.shapes.add_picture(
            io.BytesIO(qr_png),
            int(W * left / 1101),
            int(H * top / 682),
            int(W * (right - left) / 1101),
            int(H * (bottom - top) / 682),
        )

        if is_cn:
            add_cust(
                sl.shapes,
                0,
                0.71 * H,
                W,
                0.29 * H,
                [
                    ("M", 0, 676),
                    ("C", 305, 1100, 870, 1160, 1000, 0),
                    ("L", 1000, 1000),
                    ("L", 0, 1000),
                    ("Z",),
                ],
                fill="024B46",
            )
            add_cust(
                sl.shapes,
                0,
                0.905 * H,
                0.42 * W,
                0.095 * H,
                [
                    ("M", 0, 0),
                    ("C", 285, 562, 746, 890, 1000, 890),
                    ("L", 1000, 1000),
                    ("L", 0, 1000),
                    ("Z",),
                ],
                fill="C2743E",
            )
            group = sl.shapes.add_group_shape()
            trace_logo(group, artwork[idx])
            add_div(sl, 0.198 * W, 0.755 * W, 0.276 * H)
            add_div(sl, 0.133 * W, 0.399 * W, 0.557 * H)
        else:
            add_cust(
                sl.shapes,
                0,
                0.681 * H,
                W,
                0.319 * H,
                [
                    ("M", 0, 0),
                    ("C", 130, 565, 178, 500, 300, 570),
                    ("C", 445, 645, 491, 853, 649, 1000),
                    ("L", 1000, 1000),
                    ("L", 0, 1000),
                    ("Z",),
                ],
                fill="024B46",
            )
            add_cust(
                sl.shapes,
                0,
                0.740 * H,
                0.66 * W,
                0.258 * H,
                [("M", 0, 0), ("C", 465, 785, 550, 254, 1000, 1000)],
                line="C2743E",
                lpt=1.5,
            )
            add_div(sl, 0.060 * W, 0.360 * W, 0.303 * H)
            iw_b = int(0.034 * W)
            for k, ic_key in enumerate(("leaf", "cycle", "shield", "globe")):
                cx = (0.080 + 0.094 * k) * W
                add_cust(
                    sl.shapes,
                    cx - iw_b / 2,
                    0.887 * H,
                    iw_b,
                    iw_b,
                    ICONS[ic_key],
                    line="F8F6F0",
                    lpt=1.4,
                )

        add_line(
            sl,
            0.50 * W,
            (0.406 if is_cn else 0.312) * H,
            0.50 * W,
            (0.917 if is_cn else 0.817) * H,
            "B8C5C0",
            0.9,
        )
        bw = int(0.034 * W)
        b_tops = (
            (0.615 * H, 0.702 * H, 0.797 * H)
            if is_cn
            else (0.521 * H, 0.600 * H, 0.676 * H)
        )
        for bt, (ik, fl) in zip(
            b_tops, (("phone", True), ("mail", False), ("pin", False))
        ):
            bg = sl.shapes.add_shape(
                MSO_SHAPE.ROUNDED_RECTANGLE, int(0.08 * W), int(bt), bw, bw
            )
            bg.adjustments[0] = 0.22
            bg.fill.solid()
            bg.fill.fore_color.rgb = RGBColor.from_string("014644")
            bg.line.fill.background()
            add_cust(
                sl.shapes,
                0.08 * W + 0.21 * bw,
                bt + 0.21 * bw,
                0.58 * bw,
                0.58 * bw,
                ICONS[ik],
                fill=("FFFFFF" if fl else None),
                line=(None if fl else "FFFFFF"),
                lpt=1.4,
            )

        dia = int(0.063 * W)
        for ct, ik in zip(
            (
                (0.430 * H, 0.630 * H, 0.797 * H)
                if is_cn
                else (0.370 * H, 0.541 * H, 0.694 * H)
            ),
            ("drop", "leaf", "box"),
        ):
            c = sl.shapes.add_shape(MSO_SHAPE.OVAL, int(0.53 * W), int(ct), dia, dia)
            c.fill.solid()
            c.fill.fore_color.rgb = RGBColor.from_string("EEF1EC")
            c.line.fill.background()
            add_cust(
                sl.shapes,
                0.53 * W + 0.22 * dia,
                ct + 0.22 * dia,
                0.56 * dia,
                0.56 * dia,
                ICONS[ik],
                line="024B46",
                lpt=1.4,
            )
        for sy in (0.602 * H, 0.767 * H) if is_cn else (0.521 * H, 0.671 * H):
            add_line(sl, 0.53 * W, sy, 0.85 * W, sy, "B8C5C0", 0.75)

        # 2. Capsule & all editable text boxes (strictly non-overlapping, higher z-order than shapes)
        cap = sl.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE,
            int(0.53 * W),
            int((0.333 if is_cn else 0.287) * H),
            int((0.13 if is_cn else 0.20) * W),
            int(0.052 * H),
        )
        cap.adjustments[0] = 0.5
        cap.fill.solid()
        cap.fill.fore_color.rgb = RGBColor.from_string("024B46")
        cap.line.fill.background()
        cap.text_frame.margin_left = cap.text_frame.margin_right = (
            cap.text_frame.margin_top
        ) = cap.text_frame.margin_bottom = 0
        cp = cap.text_frame.paragraphs[0]
        cp.alignment = PP_ALIGN.CENTER
        set_run(
            cp,
            "主 营" if is_cn else "MAIN BUSINESS",
            10.5 if is_cn else 10.0,
            "FFFFFF",
            True,
            "Arial" if not is_cn else "Microsoft YaHei",
        )

        if is_cn:
            add_tb(
                sl,
                0.190 * W,
                0.095 * H,
                0.60 * W,
                0.083 * H,
                [[("福建蓝屿新材科技有限公司", 27, "014644", True)]],
            )
            add_tb(
                sl,
                0.195 * W,
                0.200 * H,
                0.58 * W,
                0.055 * H,
                [
                    [
                        (
                            "FUJIAN LANYU NOVA MATERIALS CO., LTD.",
                            15,
                            "C2743E",
                            False,
                            "Arial",
                            "Microsoft YaHei",
                            120,
                        )
                    ]
                ],
            )
            add_tb(
                sl,
                0.128 * W,
                0.355 * H,
                0.33 * W,
                0.154 * H,
                [[("沈知行", 55, "014644", False, "KaiTi", "KaiTi")]],
            )
            add_tb(
                sl,
                0.130 * W,
                0.610 * H,
                0.33 * W,
                0.050 * H,
                [
                    [
                        ("M.P. ", 15, "024B46", True, "Arial"),
                        ("139 4826 7153", 19, "222222", True, "Arial"),
                    ]
                ],
            )
            add_tb(
                sl,
                0.130 * W,
                0.704 * H,
                0.33 * W,
                0.040 * H,
                [[("z.xing@lanyunova.com", 14, "2B2B2B", False, "Arial")]],
            )
            add_tb(
                sl,
                0.130 * W,
                0.802 * H,
                0.33 * W,
                0.072 * H,
                [
                    [("福建省厦门市海沧区云创大道88号", 13.3, "2B2B2B")],
                    [("蓝湾创新中心12层1208室", 13.3, "2B2B2B")],
                ],
            )
            groups = [
                ("环保涂层：", ("水性树脂", "功能助剂", "高阻隔涂层")),
                ("绿色材料：", ("可降解薄膜", "纸塑复合材料")),
                ("应用方案：", ("工业胶黏剂", "包装表面处理")),
            ]
        else:
            add_tb(
                sl,
                0.055 * W,
                0.064 * H,
                0.66 * W,
                0.205 * H,
                [
                    [("FUJIAN LANYU NOVA", 35, "014644", True, "Arial")],
                    [("MATERIALS CO., LTD.", 31, "014644", True, "Arial")],
                ],
            )
            add_tb(
                sl,
                0.070 * W,
                0.338 * H,
                0.41 * W,
                0.13 * H,
                [[("Ethan Shen", 43, "014644", False, "Segoe Script")]],
            )
            add_tb(
                sl,
                0.130 * W,
                0.519 * H,
                0.33 * W,
                0.050 * H,
                [
                    [
                        ("M.P. ", 15, "024B46", True, "Arial"),
                        ("139 4826 7153", 19, "222222", True, "Arial"),
                    ]
                ],
            )
            add_tb(
                sl,
                0.130 * W,
                0.599 * H,
                0.33 * W,
                0.040 * H,
                [[("z.xing@lanyunova.com", 13, "2B2B2B", False, "Arial")]],
            )
            add_tb(
                sl,
                0.130 * W,
                0.677 * H,
                0.33 * W,
                0.090 * H,
                [
                    [
                        (
                            "Suite 1208, BlueBay Innovation Center,",
                            12.4,
                            "2B2B2B",
                            False,
                            "Arial",
                        )
                    ],
                    [("No. 88 Yunchuang Avenue,", 12.4, "2B2B2B", False, "Arial")],
                    [
                        (
                            "Haicang District, Xiamen, Fujian, China",
                            12.4,
                            "2B2B2B",
                            False,
                            "Arial",
                        )
                    ],
                ],
            )
            groups = [
                (
                    "ECO COATINGS:",
                    ("Water-based resins", "Functional additives", "Barrier coatings"),
                ),
                (
                    "GREEN MATERIALS:",
                    ("Biodegradable films", "Paper-plastic composites"),
                ),
                (
                    "APPLICATION SOLUTIONS:",
                    ("Industrial adhesives", "Packaging surface treatment"),
                ),
            ]
            for k, word in enumerate(
                ("SUSTAINABLE", "INNOVATIVE", "RELIABLE", "GLOBAL")
            ):
                cx = (0.080 + 0.094 * k) * W
                add_tb(
                    sl,
                    cx - 0.065 * W,
                    0.956 * H,
                    0.13 * W,
                    0.039 * H,
                    [[(word, 8.5, "FFFFFF", True, "Arial")]],
                    PP_ALIGN.CENTER,
                )

        f_lat = "Microsoft YaHei" if is_cn else "Arial"
        for (gt, gh), (title, items) in zip(
            (
                ((0.409 * H, 0.175 * H), (0.626 * H, 0.132 * H), (0.795 * H, 0.125 * H))
                if is_cn
                else (
                    (0.373 * H, 0.142 * H),
                    (0.550 * H, 0.10 * H),
                    (0.70 * H, 0.108 * H),
                )
            ),
            groups,
        ):
            ps = [[(title, 14.5 if is_cn else 11.8, "014644", True, f_lat)]] + [
                [(it, 12.2 if is_cn else 10.7, "2B2B2B", False, f_lat)] for it in items
            ]
            add_tb(sl, (0.610 if is_cn else 0.622) * W, gt, 0.360 * W, gh, ps)

    for slide in prs.slides:
        for effect in slide._element.xpath(".//a:effectRef"):
            effect.set("idx", "0")
    prs.save(os.path.join(out_dir, "business_card.pptx"))


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
