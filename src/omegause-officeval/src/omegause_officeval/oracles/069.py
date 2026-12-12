"""Match the diagram boxes to their reference styles and refresh the slide preview."""

import copy
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

from lxml import etree
from pptx import Presentation

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS = {"a": A, "p": P}


def find_shape(tree, keyword):
    key = keyword.replace(" ", "")
    hits = [
        sp
        for sp in tree.findall("p:sp", NS)
        if key in "".join(t.text or "" for t in sp.iter(f"{{{A}}}t")).replace(" ", "")
    ]
    if len(hits) != 1:
        raise ValueError(
            f"Expected exactly 1 shape matching {keyword!r}, found {len(hits)}"
        )
    return hits[0]


def get_box(sp):
    xf = sp.find(".//a:xfrm", NS)
    off, ext = xf.find("a:off", NS), xf.find("a:ext", NS)
    return int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))


def apply_reference_style(tgt_sp, ref_sp, mode="topleft", force_ctr=False):
    ox, oy, ocx, ocy = get_box(tgt_sp)
    _, _, rcx, rcy = get_box(ref_sp)
    if mode == "topleft":
        nx, ny = ox, oy
    elif mode == "center_bottom":
        nx, ny = ox + (ocx - rcx) // 2, oy + ocy - rcy
    else:  # "center"
        nx, ny = ox + (ocx - rcx) // 2, oy + (ocy - rcy) // 2

    # Sync non-visual shape flags (e.g., txBox) while keeping id/name intact
    tgt_nv, ref_nv = tgt_sp.find("p:nvSpPr", NS), ref_sp.find("p:nvSpPr", NS)
    if tgt_nv is not None and ref_nv is not None:
        old_cnv, ref_cnv = tgt_nv.find("p:cNvSpPr", NS), ref_nv.find("p:cNvSpPr", NS)
        if old_cnv is not None and ref_cnv is not None:
            tgt_nv.replace(old_cnv, copy.deepcopy(ref_cnv))

    # Clone visual shape properties (roundRect, fill, border, size) and set position
    new_spPr = copy.deepcopy(ref_sp.find("p:spPr", NS))
    off = new_spPr.find("a:xfrm/a:off", NS)
    off.set("x", str(nx))
    off.set("y", str(ny))
    tgt_sp.replace(tgt_sp.find("p:spPr", NS), new_spPr)

    old_style, ref_style = tgt_sp.find("p:style", NS), ref_sp.find("p:style", NS)
    if old_style is not None:
        tgt_sp.remove(old_style)
    if ref_style is not None:
        tgt_sp.insert(list(tgt_sp).index(new_spPr) + 1, copy.deepcopy(ref_style))

    # Sync text body properties, paragraph alignment/spacing, and run formatting
    tgt_tx, ref_tx = tgt_sp.find("p:txBody", NS), ref_sp.find("p:txBody", NS)
    new_bp = copy.deepcopy(ref_tx.find("a:bodyPr", NS))
    if new_bp.get("wrap") == "none":
        new_bp.set("wrap", "square")
    if force_ctr:
        new_bp.set("anchor", "ctr")
    tgt_tx.replace(tgt_tx.find("a:bodyPr", NS), new_bp)

    old_ls, ref_ls = tgt_tx.find("a:lstStyle", NS), ref_tx.find("a:lstStyle", NS)
    if old_ls is not None:
        tgt_tx.remove(old_ls)
    if ref_ls is not None:
        tgt_tx.insert(list(tgt_tx).index(new_bp) + 1, copy.deepcopy(ref_ls))

    ref_ps = ref_tx.findall("a:p", NS)
    ref_rPr = ref_tx.find(".//a:r/a:rPr", NS)
    if ref_rPr is None:
        ref_rPr = ref_tx.find(".//a:rPr", NS)
    ref_end = ref_tx.find(".//a:endParaRPr", NS)

    for idx, p in enumerate(tgt_tx.findall("a:p", NS)):
        tmpl_pPr = ref_ps[min(idx, len(ref_ps) - 1)].find("a:pPr", NS)
        old_pPr = p.find("a:pPr", NS)
        if old_pPr is not None:
            p.remove(old_pPr)
        if tmpl_pPr is not None:
            new_pPr = copy.deepcopy(tmpl_pPr)
            if force_ctr:
                new_pPr.set("algn", "ctr")
            p.insert(0, new_pPr)
        elif force_ctr:
            p.insert(0, etree.Element(f"{{{A}}}pPr", algn="ctr"))

        old_end = p.find("a:endParaRPr", NS)
        if old_end is not None and ref_end is not None:
            p.replace(old_end, copy.deepcopy(ref_end))

    if ref_rPr is not None:
        for old_rPr in list(tgt_tx.iter(f"{{{A}}}rPr")):
            old_rPr.getparent().replace(old_rPr, copy.deepcopy(ref_rPr))
        for tag in ("r", "fld"):
            for run in tgt_tx.iter(f"{{{A}}}{tag}"):
                if run.find(f"{{{A}}}rPr") is None:
                    run.insert(0, copy.deepcopy(ref_rPr))


def refresh_thumbnail_if_present(pptx_path, thumb_entries):
    if not thumb_entries or not shutil.which("soffice") or not shutil.which("pdftoppm"):
        return
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            [
                "soffice",
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                tmp,
                pptx_path,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        pdfs = [f for f in os.listdir(tmp) if f.lower().endswith(".pdf")]
        if not pdfs:
            return
        pdf_path = os.path.join(tmp, pdfs[0])
        updated = {}
        for entry in thumb_entries:
            is_png = entry.lower().endswith(".png")
            prefix = os.path.join(tmp, "thumb")
            subprocess.run(
                [
                    "pdftoppm",
                    "-png" if is_png else "-jpeg",
                    "-r",
                    "150",
                    "-singlefile",
                    pdf_path,
                    prefix,
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            img = prefix + (".png" if is_png else ".jpg")
            if os.path.isfile(img):
                with open(img, "rb") as fh:
                    updated[entry] = fh.read()
        if updated:
            tmp_zip = pptx_path + ".tmp"
            with (
                zipfile.ZipFile(pptx_path, "r") as zin,
                zipfile.ZipFile(tmp_zip, "w") as zout,
            ):
                for info in zin.infolist():
                    zout.writestr(
                        info.filename,
                        updated.get(info.filename, zin.read(info.filename)),
                        info.compress_type,
                    )
            os.replace(tmp_zip, pptx_path)


def solve(input_dir="/workspace/input", output_dir="/workspace/output"):
    os.makedirs(output_dir, exist_ok=True)
    pptx_name = "工商层面_流程图.pptx"
    in_pptx = os.path.join(input_dir, pptx_name)
    if not os.path.isfile(in_pptx):
        cands = sorted(
            f
            for f in os.listdir(input_dir)
            if f.lower().endswith(".pptx") and not f.startswith("~$")
        )
        pptx_name = cands[0]
        in_pptx = os.path.join(input_dir, pptx_name)
    out_pptx = os.path.join(output_dir, pptx_name)

    with zipfile.ZipFile(in_pptx, "r") as zin:
        slide_xml = zin.read("ppt/slides/slide1.xml")
        root = etree.fromstring(slide_xml)
        tree = root.find(".//p:cSld/p:spTree", NS)

        ref_red = find_shape(tree, "2021年")
        ref_green = find_shape(tree, "持股55%")
        ref_pink = find_shape(tree, "持股15%")

        for kw in ("2023年", "2025年"):
            apply_reference_style(find_shape(tree, kw), ref_red, mode="topleft")
        for kw in ("持股65%", "持股35%", "持股30%", "董事会决策层"):
            apply_reference_style(find_shape(tree, kw), ref_green, mode="center_bottom")
        for kw in ("仓配试点小组", "经营执行线", "监督复核线"):
            apply_reference_style(find_shape(tree, kw), ref_pink, mode="center")
        apply_reference_style(
            find_shape(tree, "日常运营链路"), ref_pink, mode="topleft", force_ctr=True
        )

        new_slide_xml = etree.tostring(
            root, xml_declaration=True, encoding="UTF-8", standalone=True
        )
        thumbs = [n for n in zin.namelist() if n.startswith("docProps/thumbnail.")]
        with zipfile.ZipFile(out_pptx, "w") as zout:
            for info in zin.infolist():
                data = (
                    new_slide_xml
                    if info.filename == "ppt/slides/slide1.xml"
                    else zin.read(info.filename)
                )
                zout.writestr(info.filename, data, info.compress_type)

    refresh_thumbnail_if_present(out_pptx, thumbs)
    Presentation(out_pptx)


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
