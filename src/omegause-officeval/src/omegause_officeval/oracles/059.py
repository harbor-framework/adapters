#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Template ambiguity note: the prompt asks to insert the PPT into the "项目介绍材料" cell so
# clicking opens the PPT, without specifying link vs. embedded OLE or icon vs. slide preview.
# To keep the .docx self-contained across directories/machines, we embed the unmodified .pptx
# as an OLE Package (Type="Embed", ProgID="Package", DrawAspect="Icon") with a vector EMF
# PowerPoint icon captioned with the Chinese filename, centered with no extra text/links.

import copy
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
O = "urn:schemas-microsoft-com:office:office"
V = "urn:schemas-microsoft-com:vml"
PKG_CLSID = struct.pack("<IHH8s", 0x0003000C, 0, 0, b"\xc0\x00\x00\x00\x00\x00\x00\x46")


def _dir_entry(name, obj_type, color, left, right, child, clsid, start_sec, size):
    raw = (name + "\x00").encode("utf-16-le")
    return struct.pack(
        "<64sHBBIII16sIQQIQ",
        raw.ljust(64, b"\x00"),
        len(raw),
        obj_type,
        color,
        left,
        right,
        child,
        clsid,
        0,
        0,
        0,
        start_sec,
        size,
    )


def build_ole_package(pptx_bytes, pptx_name):
    ansi_name = pptx_name.encode("gbk") + b"\x00"
    ansi_path = ("C:\\" + pptx_name).encode("gbk") + b"\x00"
    w_name, w_path = (
        pptx_name.encode("utf-16-le"),
        ("C:\\" + pptx_name).encode("utf-16-le"),
    )
    body = (
        struct.pack("<H", 2)
        + ansi_name
        + ansi_path
        + struct.pack("<HHI", 0, 3, len(ansi_path))
        + ansi_path
        + struct.pack("<I", len(pptx_bytes))
        + pptx_bytes
        + struct.pack("<I", len(w_path) // 2)
        + w_path
        + struct.pack("<I", len(w_name) // 2)
        + w_name
        + struct.pack("<I", len(w_path) // 2)
        + w_path
    )
    ole10 = struct.pack("<I", len(body)) + body
    comp_obj = (
        struct.pack("<3I", 0xFFFE0001, 0x00000A03, 0xFFFFFFFF)
        + PKG_CLSID
        + struct.pack("<I", 12)
        + b"OLE Package\x00"
        + struct.pack("<I", 0)
        + struct.pack("<I", 8)
        + b"Package\x00"
        + struct.pack("<4I", 0x71B239F4, 0, 0, 0)
    )
    ole_stream = struct.pack("<5I", 0x02000001, 0, 0, 0, 0)
    ministream = (comp_obj.ljust(128, b"\x00") + ole_stream.ljust(64, b"\x00")).ljust(
        512, b"\x00"
    )
    minifat = struct.pack("<128I", 1, 0xFFFFFFFE, 0xFFFFFFFE, *([0xFFFFFFFF] * 125))

    n_data = (len(ole10) + 511) // 512
    n_fat, n_difat = 1, 0
    while True:
        need_fat = (3 + n_difat + n_fat + n_data + 127) // 128
        need_difat = 0 if need_fat <= 109 else (need_fat - 109 + 126) // 127
        if (need_fat, need_difat) == (n_fat, n_difat):
            break
        n_fat, n_difat = need_fat, need_difat

    difat_secs = list(range(3, 3 + n_difat))
    fat_secs = list(range(3 + n_difat, 3 + n_difat + n_fat))
    data_start = 3 + n_difat + n_fat
    fat = [0xFFFFFFFF] * (n_fat * 128)
    fat[0] = fat[1] = fat[2] = 0xFFFFFFFE
    for s in difat_secs:
        fat[s] = 0xFFFFFFFC
    for s in fat_secs:
        fat[s] = 0xFFFFFFFD
    for i in range(n_data - 1):
        fat[data_start + i] = data_start + i + 1
    fat[data_start + n_data - 1] = 0xFFFFFFFE

    hdr_difat = (fat_secs[:109] + [0xFFFFFFFF] * 109)[:109]
    hdr = struct.pack(
        "<8s16s5H6s9I",
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
        b"\x00" * 16,
        0x003E,
        0x0003,
        0xFFFE,
        9,
        6,
        b"\x00" * 6,
        0,
        n_fat,
        0,
        0,
        4096,
        1,
        1,
        difat_secs[0] if n_difat else 0xFFFFFFFE,
        n_difat,
    ) + struct.pack("<109I", *hdr_difat)
    difat_bytes = b"".join(
        struct.pack(
            "<128I",
            *(
                (fat_secs[109 + i * 127 : 109 + (i + 1) * 127] + [0xFFFFFFFF] * 127)[
                    :127
                ]
            ),
            difat_secs[i + 1] if i + 1 < n_difat else 0xFFFFFFFE,
        )
        for i in range(n_difat)
    )
    dir_sec = (
        _dir_entry("Root Entry", 5, 1, 0xFFFFFFFF, 0xFFFFFFFF, 1, PKG_CLSID, 2, 192)
        + _dir_entry(
            "\x01CompObj", 2, 1, 2, 3, 0xFFFFFFFF, b"\x00" * 16, 0, len(comp_obj)
        )
        + _dir_entry(
            "\x01Ole",
            2,
            0,
            0xFFFFFFFF,
            0xFFFFFFFF,
            0xFFFFFFFF,
            b"\x00" * 16,
            2,
            len(ole_stream),
        )
        + _dir_entry(
            "\x01Ole10Native",
            2,
            0,
            0xFFFFFFFF,
            0xFFFFFFFF,
            0xFFFFFFFF,
            b"\x00" * 16,
            data_start,
            len(ole10),
        )
    )
    fat_bytes = struct.pack("<%dI" % len(fat), *fat)
    return (
        hdr
        + dir_sec
        + minifat
        + ministream
        + difat_bytes
        + fat_bytes
        + ole10.ljust(n_data * 512, b"\x00")
    )


def build_pptx_icon_emf(pptx_name):
    brush = lambda ih, c, s=0: struct.pack("<6I", 39, 24, ih, s, c, 0)
    pen = lambda ih, c, w=1, s=0: struct.pack("<4I2iI", 38, 28, ih, s, w, 0, c)
    sel = lambda ih: struct.pack("<3I", 37, 12, ih)
    delo = lambda ih: struct.pack("<3I", 40, 12, ih)
    rect = lambda l, t, r, b: struct.pack("<2I4i", 43, 24, l, t, r, b)
    rrect = lambda l, t, r, b, rx, ry: struct.pack("<2I6i", 44, 32, l, t, r, b, rx, ry)

    def poly16(pts):
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return struct.pack(
            "<2I4iI",
            86,
            28 + 4 * len(pts),
            min(xs),
            min(ys),
            max(xs),
            max(ys),
            len(pts),
        ) + b"".join(struct.pack("<2h", x, y) for x, y in pts)

    def textout(y, s):
        dxs = [32 if ord(c) > 127 else (10 if c in ".:iIl1" else 20) for c in s]
        x = max(8, (368 - sum(dxs)) // 2)
        u16 = s.encode("utf-16-le")
        pad = u16 + b"\x00" * ((4 - len(u16) % 4) % 4)
        off_dx = 76 + len(pad)
        dx_b = struct.pack("<%di" % len(s), *dxs)
        return (
            struct.pack(
                "<II4iI2f2i3I4iI",
                84,
                off_dx + len(dx_b),
                x,
                y,
                x + sum(dxs),
                y + 36,
                1,
                1.0,
                1.0,
                x,
                y,
                len(s),
                76,
                0,
                0,
                0,
                -1,
                -1,
                off_dx,
            )
            + pad
            + dx_b
        )

    face = "Noto Sans CJK SC".encode("utf-16-le").ljust(64, b"\x00")
    font = (
        struct.pack("<3I5i8B", 82, 332, 10, -32, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0)
        + face
        + b"\x00" * 228
    )
    stem, ext = os.path.splitext(pptx_name)
    line1, line2 = (stem[:-2], stem[-2:] + ext) if len(stem) > 4 else (stem, ext)
    recs = [
        struct.pack("<3I", 17, 12, 8),
        struct.pack("<2I2i", 9, 16, 368, 276),
        struct.pack("<2I2i", 11, 16, 368, 276),
        struct.pack("<3I", 18, 12, 1),
        brush(1, 0x00FFFFFF),
        brush(2, 0x00DCE4FC),
        brush(3, 0x002647D2),
        brush(4, 0x00476CEB),
        brush(5, 0x00A1B5F5),
        pen(6, 0x001836B3, 2),
        pen(7, 0x001836B3, 1),
        pen(8, 0, 0, 5),
        font,
        sel(1),
        sel(6),
        poly16([(136, 16), (222, 16), (248, 42), (248, 162), (136, 162)]),
        sel(2),
        poly16([(222, 16), (222, 42), (248, 42)]),
        sel(8),
        sel(4),
        rect(184, 58, 234, 68),
        sel(5),
        rect(192, 80, 234, 88),
        rect(192, 98, 234, 106),
        rect(152, 126, 234, 134),
        rect(152, 142, 218, 150),
        sel(3),
        sel(7),
        rrect(112, 48, 188, 124, 12, 12),
        sel(8),
        sel(1),
        rect(133, 64, 144, 108),
        rrect(133, 64, 169, 91, 14, 14),
        rect(133, 64, 150, 91),
        sel(3),
        rrect(144, 72, 159, 83, 6, 6),
        rect(144, 72, 151, 83),
        sel(10),
        struct.pack("<3I", 24, 12, 0x001F1F1F),
        struct.pack("<3I", 22, 12, 0),
        textout(182, line1),
        textout(224, line2),
        sel(0x80000000),
        sel(0x80000007),
        sel(0x8000000D),
        *(delo(i) for i in (1, 2, 3, 4, 5, 6, 7, 8, 10)),
        struct.pack("<5I", 14, 20, 0, 16, 20),
    ]
    body = b"".join(recs)
    hdr = struct.pack(
        "<II8i4I2H3I4i3I2i",
        1,
        108,
        0,
        0,
        368,
        276,
        0,
        0,
        3248,
        2436,
        0x464D4520,
        0x00010000,
        108 + len(body),
        1 + len(recs),
        16,
        0,
        0,
        0,
        0,
        1920,
        1080,
        508,
        286,
        0,
        0,
        0,
        508000,
        286000,
    )
    return hdr + body


def write_docx(in_docx, out_docx, ole_bin, emf_bin, compact=False, pages=None):
    w_pt, h_pt = (90.0, 67.5) if compact else (92.0, 69.0)
    with zipfile.ZipFile(in_docx, "r") as zin:
        blobs = {n: zin.read(n) for n in zin.namelist() if not n.endswith("/")}

    ct_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
    ct_root = etree.fromstring(blobs["[Content_Types].xml"])
    have_ext = {
        (e.get("Extension") or "").lower()
        for e in ct_root.findall(f"{{{ct_ns}}}Default")
    }
    for ext, mime in (
        ("bin", "application/vnd.openxmlformats-officedocument.oleObject"),
        ("emf", "image/x-emf"),
    ):
        if ext not in have_ext:
            ct_root.insert(
                0, etree.Element(f"{{{ct_ns}}}Default", Extension=ext, ContentType=mime)
            )

    rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    rels_root = etree.fromstring(blobs["word/_rels/document.xml.rels"])
    max_id = max(
        [
            int(m.group(1))
            for e in rels_root
            for m in [re.match(r"^rId(\d+)$", e.get("Id") or "")]
            if m
        ],
        default=0,
    )
    ole_rid, img_rid = f"rId{max_id + 1}", f"rId{max_id + 2}"
    ole_idx = next(
        i for i in range(1, 999) if f"word/embeddings/oleObject{i}.bin" not in blobs
    )
    img_idx = next(i for i in range(1, 999) if f"word/media/image{i}.emf" not in blobs)
    ole_part, img_part = (
        f"word/embeddings/oleObject{ole_idx}.bin",
        f"word/media/image{img_idx}.emf",
    )
    etree.SubElement(
        rels_root,
        f"{{{rel_ns}}}Relationship",
        Id=ole_rid,
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject",
        Target=ole_part[5:],
    )
    etree.SubElement(
        rels_root,
        f"{{{rel_ns}}}Relationship",
        Id=img_rid,
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
        Target=img_part[5:],
    )

    doc_str = blobs["word/document.xml"].decode("utf-8", "ignore")
    shape_id = next(
        f"_x0000_i{i}" for i in range(1025, 9999) if f"_x0000_i{i}" not in doc_str
    )
    doc_root = etree.fromstring(blobs["word/document.xml"])
    body = doc_root.find(f"{{{W}}}body")
    col_cnt = lambda t: (
        len(t.find(f"{{{W}}}tblGrid").findall(f"{{{W}}}gridCol"))
        if t.find(f"{{{W}}}tblGrid") is not None
        else 0
    )
    form_tbl = max(
        (t for t in body.findall(f"{{{W}}}tbl") if col_cnt(t) == 2),
        key=lambda t: len(t.findall(f"{{{W}}}tr")),
    )
    rows = form_tbl.findall(f"{{{W}}}tr")
    target_tr = next(
        (
            tr
            for tr in rows
            if re.sub(
                r"\s+",
                "",
                "".join(
                    t.text or "" for t in tr.findall(f"{{{W}}}tc")[0].iter(f"{{{W}}}t")
                ),
            )
            == "项目介绍材料"
        ),
        rows[-1],
    )

    trPr = target_tr.find(f"{{{W}}}trPr")
    if trPr is None:
        trPr = etree.Element(f"{{{W}}}trPr")
        target_tr.insert(0, trPr)
    trH = trPr.find(f"{{{W}}}trHeight")
    if trH is not None:
        if trH.get(f"{{{W}}}hRule") == "exact":
            trH.set(f"{{{W}}}hRule", "atLeast")
        if (trH.get(f"{{{W}}}val") or "").isdigit() and int(
            trH.get(f"{{{W}}}val")
        ) < int(h_pt * 20) + 20:
            trH.set(f"{{{W}}}val", str(int(h_pt * 20) + 20))
    if trPr.find(f"{{{W}}}cantSplit") is None:
        etree.SubElement(trPr, f"{{{W}}}cantSplit")

    target_tc = target_tr.findall(f"{{{W}}}tc")[1]
    old_ps = target_tc.findall(f"{{{W}}}p")
    for p in old_ps:
        target_tc.remove(p)

    parser = etree.XMLParser(remove_blank_text=True)

    def empty_p():
        if not compact and old_ps:
            p = copy.deepcopy(old_ps[0])
            for ch in list(p):
                if ch.tag != f"{{{W}}}pPr":
                    p.remove(ch)
            return p
        sp = 'w:line="120" w:lineRule="exact"' if compact else ""
        return etree.fromstring(
            f'<w:p xmlns:w="{W}"><w:pPr><w:spacing w:before="0" w:after="0" {sp}/><w:rPr><w:sz w:val="8"/></w:rPr></w:pPr></w:p>',
            parser,
        )

    obj_p = etree.fromstring(
        f'<w:p xmlns:w="{W}" xmlns:r="{R}" xmlns:v="{V}" xmlns:o="{O}">'
        f'<w:pPr><w:spacing w:before="0" w:after="0"/><w:jc w:val="center"/></w:pPr>'
        f'<w:r><w:rPr><w:rFonts w:ascii="Noto Serif CJK SC" w:hAnsi="Noto Serif CJK SC" w:eastAsia="Noto Serif CJK SC"/>'
        f'<w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr>'
        f'<w:object w:dxaOrig="{int(w_pt * 20)}" w:dyaOrig="{int(h_pt * 20)}">'
        f'<v:shapetype id="_x0000_t75" coordsize="21600,21600" o:spt="75" o:preferrelative="t" path="m@4@5l@4@11@9@11@9@5xe" filled="f" stroked="f">'
        f'<v:stroke joinstyle="miter"/><v:path o:extrusionok="f" gradientshapeok="t" o:connecttype="rect"/><o:lock v:ext="edit" aspectratio="t"/></v:shapetype>'
        f'<v:shape id="{shape_id}" type="#_x0000_t75" style="width:{w_pt:g}pt;height:{h_pt:g}pt" o:ole="">'
        f'<v:imagedata r:id="{img_rid}" o:title=""/></v:shape>'
        f'<o:OLEObject Type="Embed" ProgID="Package" ShapeID="{shape_id}" DrawAspect="Icon" ObjectID="_1800000001" r:id="{ole_rid}"/>'
        f"</w:object></w:r></w:p>",
        parser,
    )

    n_empty = 3 if compact else max(3, len(old_ps) - 1)
    target_tc.append(empty_p())
    target_tc.append(obj_p)
    for _ in range(n_empty - 1):
        target_tc.append(empty_p())

    if pages is not None and "docProps/app.xml" in blobs:
        app_root = etree.fromstring(blobs["docProps/app.xml"])
        app_ns = app_root.tag.split("}")[0].lstrip("{") if "}" in app_root.tag else ""
        p_tag = f"{{{app_ns}}}Pages" if app_ns else "Pages"
        p_el = app_root.find(p_tag)
        if p_el is None:
            p_el = etree.SubElement(app_root, p_tag)
        p_el.text = str(pages)
        blobs["docProps/app.xml"] = etree.tostring(
            app_root, xml_declaration=True, encoding="UTF-8", standalone=True
        )

    blobs["[Content_Types].xml"] = etree.tostring(
        ct_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )
    blobs["word/_rels/document.xml.rels"] = etree.tostring(
        rels_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )
    blobs["word/document.xml"] = etree.tostring(
        doc_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )
    blobs[ole_part] = ole_bin
    blobs[img_part] = emf_bin
    with zipfile.ZipFile(
        out_docx, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1
    ) as zout:
        for name, data in blobs.items():
            zout.writestr(name, data)


def rendered_page_count(docx_path):
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(
            [
                soffice,
                f"-env:UserInstallation=file://{td}/prof",
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                td,
                docx_path,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=90,
            check=False,
        )
        pdfs = [f for f in os.listdir(td) if f.lower().endswith(".pdf")]
        if not pdfs:
            return None
        pdf_path = os.path.join(td, pdfs[0])
        if shutil.which("pdfinfo"):
            out = subprocess.run(
                ["pdfinfo", pdf_path],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            ).stdout
            m = re.search(r"^Pages:\s*(\d+)", out, re.M)
            if m:
                return int(m.group(1))
        with open(pdf_path, "rb") as fh:
            return len(re.findall(rb"/Type\s*/Page\b(?!s)", fh.read())) or None


def main():
    in_arg = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_arg = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    in_dir = (
        os.path.dirname(os.path.abspath(in_arg))
        if in_arg.lower().endswith(".docx")
        else in_arg
    )
    files = sorted(os.listdir(in_dir))
    docx_name = (
        os.path.basename(in_arg)
        if in_arg.lower().endswith(".docx")
        else (
            "青梧谷灵MR共创计划_项目申报书.docx"
            if "青梧谷灵MR共创计划_项目申报书.docx" in files
            else next(
                f
                for f in files
                if f.lower().endswith(".docx") and not f.startswith("~$")
            )
        )
    )
    pptx_name = (
        "青梧谷灵MR共创计划.pptx"
        if "青梧谷灵MR共创计划.pptx" in files
        else next(
            f for f in files if f.lower().endswith(".pptx") and not f.startswith("~$")
        )
    )
    out_docx = (
        out_arg
        if out_arg.lower().endswith(".docx")
        else os.path.join(out_arg, docx_name)
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_docx)), exist_ok=True)

    in_docx = os.path.join(in_dir, docx_name)
    with open(os.path.join(in_dir, pptx_name), "rb") as fh:
        pptx_bytes = fh.read()
    ole_bin, emf_bin = (
        build_ole_package(pptx_bytes, pptx_name),
        build_pptx_icon_emf(pptx_name),
    )

    compact = False
    write_docx(in_docx, out_docx, ole_bin, emf_bin, compact=False)
    pages = rendered_page_count(out_docx)
    if pages is not None and pages > 4:
        compact = True
        write_docx(in_docx, out_docx, ole_bin, emf_bin, compact=True)
        pages = rendered_page_count(out_docx)
    if pages is not None:
        write_docx(in_docx, out_docx, ole_bin, emf_bin, compact=compact, pages=pages)


if __name__ == "__main__":
    main()
