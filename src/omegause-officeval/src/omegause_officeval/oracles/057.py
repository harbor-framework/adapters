#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Trace the source chemical scheme as editable bonds and labels.

The two marked groups use one straight line. All other labels, bonds and
attachments follow the provided drawing.
"""

import math
import os
import struct
import sys
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Pt

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
INK = RGBColor(0x11, 0x11, 0x11)
EMU_PER_PX = 9525


def read_image_size(in_dir: str) -> tuple[int, int]:
    for name in ("image.png", "化学式.png"):
        path = os.path.join(in_dir, name)
        if not os.path.isfile(path):
            continue
        try:
            from PIL import Image

            with Image.open(path) as im:
                return im.size
        except Exception:
            with open(path, "rb") as f:
                hdr = f.read(24)
            if hdr[:8] == b"\x89PNG\r\n\x1a\n" and hdr[12:16] == b"IHDR":
                w, h = struct.unpack(">II", hdr[16:24])
                if w > 0 and h > 0:
                    return w, h
    return 877, 452


class SchemeCanvas:
    def __init__(self, slide, sx: float, sy: float, u: float):
        self.slide = slide
        self.sx, self.sy, self.u = sx, sy, u

    def anchor(self, x: float, y: float) -> tuple[float, float]:
        return x * self.sx * EMU_PER_PX, y * self.sy * EMU_PER_PX

    def bond(self, p1, p2, trim1: float = 0.0, trim2: float = 0.0, arrow: bool = False):
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        d = math.hypot(dx, dy)
        ux, uy = dx / d, dy / d
        q1 = (p1[0] + trim1 * self.u * ux, p1[1] + trim1 * self.u * uy)
        q2 = (p2[0] - trim2 * self.u * ux, p2[1] - trim2 * self.u * uy)
        sp = self.slide.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT,
            Emu(round(q1[0])),
            Emu(round(q1[1])),
            Emu(round(q2[0])),
            Emu(round(q2[1])),
        )
        sp.line.color.rgb = INK
        sp.line.width = Pt(1.5)
        st = sp._element.find(P + "style")
        if st is not None:
            sp._element.remove(st)
        if arrow:
            ln = sp._element.find(".//" + A + "ln")
            etree.SubElement(ln, A + "tailEnd").set("type", "triangle")

    def inner_double(self, p1, p2, center, offset: float, shrink: float):
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        d = math.hypot(dx, dy)
        ux, uy = dx / d, dy / d
        nx, ny = -uy, ux
        mx, my = (p1[0] + p2[0]) * 0.5, (p1[1] + p2[1]) * 0.5
        if (center[0] - mx) * nx + (center[1] - my) * ny < 0:
            nx, ny = -nx, -ny
        off, sh = offset * self.u, shrink * self.u
        self.bond(
            (p1[0] + off * nx + sh * ux, p1[1] + off * ny + sh * uy),
            (p2[0] + off * nx - sh * ux, p2[1] + off * ny - sh * uy),
        )

    def label(
        self,
        pt,
        parts: list[tuple[str, bool]],
        font_pt: float = 10.5,
        nudge_x: float = 0.0,
    ):
        n_ch = sum(len(s) for s, _ in parts)
        w, h = max(18.0, n_ch * 8.5 + 6.0) * self.u, 16.0 * self.u
        tb = self.slide.shapes.add_textbox(
            Emu(round(pt[0] + nudge_x * self.u - w * 0.5)),
            Emu(round(pt[1] - h * 0.5)),
            Emu(round(w)),
            Emu(round(h)),
        )
        tf = tb.text_frame
        tf.word_wrap = False
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        for text, is_sub in parts:
            r = p.add_run()
            r.text = text
            r.font.name = "Arial"
            r.font.size = Pt(font_pt)
            r.font.color.rgb = INK
            if is_sub:
                r._r.find(A + "rPr").set("baseline", "-25000")

    def line(self, start, end, arrow=False):
        self.bond(self.anchor(*start), self.anchor(*end), arrow=arrow)

    def text(self, at, parts, font=10.5):
        self.label(self.anchor(*at), parts, font_pt=font)

    def polygon(self, vertices, labels, double_edges):
        points = [self.anchor(*pt) for pt in vertices]
        for index, point in enumerate(points):
            end_index = (index + 1) % len(points)
            self.bond(
                point,
                points[end_index],
                7 if index in labels else 0,
                7 if end_index in labels else 0,
            )
        center = tuple(sum(pt[c] for pt in points) / len(points) for c in (0, 1))
        for start, end in double_edges:
            self.inner_double(points[start], points[end], center, 5, 7.5)
        for index, atom in labels.items():
            self.label(points[index], [(atom, False)])

    def pyrazine(self, offset_x, offset_y):
        vertices = [(105, 42), (141, 63), (141, 105), (105, 126), (69, 105), (69, 63)]
        shifted = [(x + offset_x, y + offset_y) for x, y in vertices]
        self.polygon(shifted, {0: "N", 3: "N"}, [(0, 1), (2, 3), (4, 5)])
        self.line((69 + offset_x, 105 + offset_y), (43 + offset_x, 121 + offset_y))
        self.text((29 + offset_x, 129 + offset_y), [("Cl", False)])
        return shifted[1]

    def dimethyl_branch(
        self, ring, nitrogen, stem, carbon, terminal_up, terminal_right
    ):
        self.line(ring, stem)
        self.line(stem, carbon)
        self.bond(self.anchor(*carbon), self.anchor(*nitrogen), trim2=7)
        self.text(nitrogen, [("N", False)])
        for endpoint in (terminal_up, terminal_right):
            self.bond(self.anchor(*nitrogen), self.anchor(*endpoint), trim1=7)


def build_scheme(in_dir: str, out_dir: str):
    img_w, img_h = read_image_size(in_dir)
    prs = Presentation()
    prs.slide_width = Emu(img_w * EMU_PER_PX)
    prs.slide_height = Emu(img_h * EMU_PER_PX)
    blank = next(
        (ly for ly in prs.slide_layouts if len(ly.placeholders) == 0),
        prs.slide_layouts[6],
    )
    slide = prs.slides.add_slide(blank)
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

    sx, sy = img_w / 877.0, img_h / 452.0
    cv = SchemeCanvas(slide, sx, sy, min(sx, sy) * EMU_PER_PX)
    ring = cv.pyrazine(0, 0)
    cv.line(ring, (175, 42))
    cv.line((175, 42), (205, 59))
    cv.text((218, 65), [("Cl", False)])
    cv.text((273, 84), [("+", False)], font=13)
    cv.text(
        (376, 89),
        [("(CH", False), ("3", True), (")", False), ("2", True), ("NH", False)],
        font=12,
    )
    cv.line((462, 84), (557, 84), arrow=True)

    cv.dimethyl_branch(
        cv.pyrazine(550, 0), (774, 51), (727, 42), (757, 59), (774, 9), (805, 67)
    )
    cv.dimethyl_branch(
        cv.pyrazine(-21, 240),
        (201, 293),
        (155, 284),
        (185, 301),
        (201, 253),
        (229, 309),
    )
    cv.text((254, 325), [("+", False)], font=13)

    cv.polygon(
        [(374, 215), (408, 237), (395, 278), (357, 278), (342, 243)],
        {0: "N", 2: "N", 4: "N"},
        [(1, 2), (4, 0)],
    )
    cv.line((357, 278), (345, 299))
    cv.text((338, 309), [("O", False)])
    cv.line((335, 320), (335, 342))
    cv.line((340, 320), (340, 342))
    cv.line((338, 343), (317, 357))
    cv.text((298, 361), [("H", False), ("3", True), ("C", False)])
    cv.line((338, 343), (365, 358))
    cv.text((376, 362), [("O", False)])
    cv.line((386, 362), (405, 362))
    cv.text((428, 362), [("CH", False), ("3", True)])
    cv.line((476, 327), (573, 327), arrow=True)

    ring = cv.pyrazine(554, 259)
    cv.line(ring, (730, 303))
    cv.line((730, 303), (760, 320))
    cv.text((768, 326), [("N", False)])
    cv.line((768, 338), (768, 368))
    cv.line((779, 320), (798, 306))
    cv.line((798, 306), (826, 325))
    cv.line((801, 302), (828, 320))
    cv.text((836, 327), [("O", False)])
    cv.line((794, 306), (807, 258))
    cv.line((800, 306), (813, 258))
    cv.polygon(
        [(830, 195), (865, 218), (852, 258), (810, 258), (790, 222)],
        {0: "N", 2: "N", 4: "N"},
        [(1, 2), (4, 0)],
    )

    os.makedirs(out_dir, exist_ok=True)
    prs.save(os.path.join(out_dir, "editable_chemical_scheme.pptx"))


if __name__ == "__main__":
    in_path = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_path = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    build_scheme(in_path, out_path)
