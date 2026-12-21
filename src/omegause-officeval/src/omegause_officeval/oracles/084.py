#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Template ambiguities:
# 1. Prompt writes "打印进账单" ("账"), while the existing P2:R2 form button in 进账单打印.xlsx
#    uses "打印进帐单" ("帐"); we preserve the existing button caption/style and bind its macro.
# 2. Input 划拨进账单!Print_Area is $A$1:$U$8, whereas the full ticket layout (row 9 note + W2 seq)
#    spans $A$1:$W$9; we set both Print_Area and macro .PrintArea to $A$1:$W$9 fitted on 1 A4 page.

import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile

NOSTREAM, FREESECT, ENDOFCHAIN, FATSECT = 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD
MACRO_NAME = "PreviewTransferSlip"
MACRO_REF = f"[0]!{MACRO_NAME}"

VBA_MODULE_CODE = """Attribute VB_Name = "Module1"
Option Explicit

Public Sub PreviewTransferSlip()
    On Error GoTo ErrHandler
    Dim origSheet As Object
    Dim ws As Worksheet
    Dim oldVisible As XlSheetVisibility

    Set origSheet = ActiveSheet
    Set ws = ThisWorkbook.Worksheets("划拨进账单")
    oldVisible = ws.Visible
    If oldVisible <> xlSheetVisible Then
        ws.Visible = xlSheetVisible
    End If

    With ws.PageSetup
        .PrintArea = "$A$1:$W$9"
        .PaperSize = xlPaperA4
        .Zoom = False
        .FitToPagesWide = 1
        .FitToPagesTall = 1
    End With

    ws.Select
    ws.Range("A1:W9").Select
    ws.PrintPreview

Cleanup:
    On Error Resume Next
    If oldVisible <> xlSheetVisible And Not ws Is Nothing Then
        ws.Visible = oldVisible
    End If
    If Not origSheet Is Nothing Then
        origSheet.Select
    End If
    Exit Sub

ErrHandler:
    MsgBox "无法打开划拨进账单打印预览：" & Err.Description, vbExclamation, "提示"
    Resume Cleanup
End Sub
""".replace("\r\n", "\n").replace("\n", "\r\n")


def _ovba_compress(data: bytes) -> bytes:
    out, pos = bytearray(b"\x01"), 0
    while pos + 4096 < len(data):
        out += struct.pack("<H", 0x3FFF) + data[pos:pos + 4096]
        pos += 4096
    tail, body = data[pos:], bytearray()
    for i in range(0, len(tail), 8):
        body.append(0x00)
        body.extend(tail[i:i + 8])
    out += struct.pack("<H", 0xB000 | (len(body) - 1)) + body
    return bytes(out)


def _doc_module_src(name: str, is_wb: bool) -> bytes:
    cls = "00020819" if is_wb else "00020820"
    lines = [
        f'Attribute VB_Name = "{name}"',
        f'Attribute VB_Base = "0{{{cls}-0000-0000-C000-000000000046}}"',
        "Attribute VB_GlobalNameSpace = False", "Attribute VB_Creatable = False",
        "Attribute VB_PredeclaredId = True", "Attribute VB_Exposed = True",
        "Attribute VB_TemplateDerived = False", "Attribute VB_Customizable = True", "",
    ]
    return "\r\n".join(lines).encode("gbk")


def _build_vba_project(wb_code: str, sheet_codes: list[str]) -> bytes:
    mods = [(wb_code, True)] + [(c, True) for c in sheet_codes] + [("Module1", False)]
    ref_n, ref_u = b"stdole", "stdole".encode("utf-16le")
    libid = b"*\\G{00020430-0000-0000-C000-000000000046}#2.0#0#C:\\Windows\\System32\\stdole2.tlb#OLE Automation"
    d = bytearray()
    d += struct.pack("<HIIHIIHIIHIH", 1, 4, 1, 2, 4, 0x0409, 0x14, 4, 0x0409, 3, 2, 936)
    d += struct.pack("<HI", 4, 10) + b"VBAProject"
    d += struct.pack("<HIHIHIHIHIIHIIHIIHHIHI", 5, 0, 0x40, 0, 6, 0, 0x3D, 0, 7, 4, 0, 8, 4, 0, 9, 4, 1, 1, 0x0C, 0, 0x3C, 0)
    d += struct.pack("<HI", 0x16, len(ref_n)) + ref_n + struct.pack("<HI", 0x3E, len(ref_u)) + ref_u
    d += struct.pack("<HII", 0x0D, len(libid) + 10, len(libid)) + libid + struct.pack("<IH", 0, 0)
    d += struct.pack("<HIHHIH", 0x0F, 2, len(mods), 0x13, 2, 0xFFFF)
    for name, is_doc in mods:
        mb, u16 = name.encode("gbk"), name.encode("utf-16le")
        d += struct.pack("<HI", 0x19, len(mb)) + mb + struct.pack("<HI", 0x47, len(u16)) + u16
        d += struct.pack("<HI", 0x1A, len(mb)) + mb + struct.pack("<HI", 0x32, len(u16)) + u16
        d += struct.pack("<HIHIHIIHIIHIHHIHI", 0x1C, 0, 0x48, 0, 0x31, 4, 0, 0x1E, 4, 0, 0x2C, 2, 0xFFFF, 0x22 if is_doc else 0x21, 0, 0x2B, 0)
    d += struct.pack("<HI", 0x10, 0)

    proj_lines = ['ID="{3B7C8860-D78F-101B-B9B5-04021C009402}"']
    proj_lines += [f"Document={n}/&H00000000" for n, is_doc in mods if is_doc]
    proj_lines += ["Module=Module1", 'Name="VBAProject"', 'HelpContextID="0"', 'VersionCompatible32="393222000"', "",
                   "[Host Extender Info]", "&H00000001={3832D640-CF90-11CF-8E43-00A0C911005A};VBE;&H00000000", ""]
    wm = b"".join(n.encode("gbk") + b"\x00" + n.encode("utf-16le") + b"\x00\x00" for n, _ in mods) + b"\x00\x00"

    vba_streams = [("_VBA_PROJECT", b"\xCC\x61\xFF\xFF\x00\x00\x00"), ("dir", _ovba_compress(bytes(d)))]
    for i, (n, is_doc) in enumerate(mods):
        raw = _doc_module_src(n, i == 0) if is_doc else VBA_MODULE_CODE.encode("gbk")
        vba_streams.append((n, _ovba_compress(raw)))

    entries = [
        {"name": "Root Entry", "type": 5, "data": b""},
        {"name": "VBA", "type": 1, "data": b""},
        {"name": "PROJECT", "type": 2, "data": "\r\n".join(proj_lines).encode("gbk")},
        {"name": "PROJECTwm", "type": 2, "data": wm},
    ] + [{"name": k, "type": 2, "data": v} for k, v in vba_streams]
    for e in entries:
        e.update({"color": 1, "left": NOSTREAM, "right": NOSTREAM, "child": NOSTREAM, "start": 0, "size": 0})

    def link(parent: int, cids: list[int]) -> None:
        ordered = sorted(cids, key=lambda idx: (len(entries[idx]["name"]), entries[idx]["name"].upper()))
        max_d = len(ordered).bit_length() - 1
        def rec(lo: int, hi: int, depth: int) -> int:
            if lo >= hi:
                return NOSTREAM
            mid = (lo + hi) // 2
            idx = ordered[mid]
            entries[idx]["color"] = 1 if (depth == 0 or depth < max_d) else 0
            entries[idx]["left"], entries[idx]["right"] = rec(lo, mid, depth + 1), rec(mid + 1, hi, depth + 1)
            return idx
        entries[parent]["child"] = rec(0, len(ordered), 0)

    link(0, [1, 2, 3])
    link(1, list(range(4, len(entries))))

    mini, minifat, sectors, fat = bytearray(), [], [], []
    for e in entries:
        if e["type"] == 2:
            e["size"], e["start"] = len(e["data"]), len(minifat)
            nm = (len(e["data"]) + 63) // 64
            mini.extend(e["data"].ljust(nm * 64, b"\x00"))
            minifat.extend([e["start"] + k + 1 for k in range(nm - 1)] + [ENDOFCHAIN])

    def add_chain(blob: bytes) -> int:
        start, n = len(sectors), (len(blob) + 511) // 512
        padded = blob.ljust(n * 512, b"\x00")
        for i in range(n):
            sectors.append(padded[i * 512:(i + 1) * 512])
            fat.append(start + i + 1 if i < n - 1 else ENDOFCHAIN)
        return start

    entries[0]["start"], entries[0]["size"] = add_chain(bytes(mini)), len(mini)
    nmf = (len(minifat) + 127) // 128
    mf_pad = minifat + [FREESECT] * (nmf * 128 - len(minifat))
    first_mf = add_chain(struct.pack(f"<{len(mf_pad)}I", *mf_pad))

    while len(entries) % 4:
        entries.append({"name": "", "type": 0, "color": 0, "left": NOSTREAM, "right": NOSTREAM, "child": NOSTREAM, "start": 0, "size": 0})
    dir_buf = bytearray()
    for e in entries:
        rn = (e["name"].encode("utf-16le") + b"\x00\x00") if e["type"] else b""
        dir_buf += struct.pack("<64sHBB3I16sI2Q3I", rn.ljust(64, b"\x00"), len(rn), e["type"], e["color"],
                               e["left"], e["right"], e["child"], b"\x00" * 16, 0, 0, 0, e["start"], e["size"], 0)
    first_dir = add_chain(bytes(dir_buf))

    fat_sec = len(sectors)
    fat.append(FATSECT)
    sectors.append(struct.pack("<128I", *(fat + [FREESECT] * (128 - len(fat)))))
    difat = [fat_sec] + [FREESECT] * 108
    hdr = struct.pack("<8s16s5H6s9I109I", b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1", b"\x00" * 16,
                      0x003E, 0x0003, 0xFFFE, 9, 6, b"\x00" * 6, 0, 1, first_dir, 0, 0x1000, first_mf, nmf, ENDOFCHAIN, 0, *difat)
    return hdr + b"".join(sectors)


def _norm_rel(base_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    segs = (base_part.rsplit("/", 1)[0] + "/" + target if "/" in base_part else target).split("/")
    out = []
    for s in segs:
        if s == "..":
            out.pop()
        elif s and s != ".":
            out.append(s)
    return "/".join(out)


def solve(in_path: str = "/workspace/input", out_path: str = "/workspace/output") -> str:
    in_file = in_path if os.path.isfile(in_path) else os.path.join(in_path, "进账单打印.xlsx")
    if not os.path.isfile(in_file):
        in_file = next(os.path.join(in_path, f) for f in sorted(os.listdir(in_path)) if f.endswith((".xlsx", ".xlsm")) and not f.startswith("~$"))
    if out_path.lower().endswith(".xlsm") and not os.path.isdir(out_path):
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        out_file = out_path
    else:
        os.makedirs(out_path, exist_ok=True)
        out_file = os.path.join(out_path, os.path.splitext(os.path.basename(in_file))[0] + ".xlsm")

    with zipfile.ZipFile(in_file, "r") as zin:
        parts = {name: zin.read(name) for name in zin.namelist()}

    wb_xml = parts["xl/workbook.xml"].decode("utf-8")
    wb_rels_xml = parts["xl/_rels/workbook.xml.rels"].decode("utf-8")
    wb_rels = {el.attrib["Id"]: _norm_rel("xl/workbook.xml", el.attrib["Target"]) for el in ET.fromstring(wb_rels_xml)}

    wb_root = ET.fromstring(wb_xml)
    wb_code = "ThisWorkbook"
    for el in wb_root.iter():
        if el.tag.endswith("workbookPr") and el.get("codeName"):
            wb_code = el.get("codeName")
    sheets = []
    for el in wb_root.iter():
        if el.tag.endswith("sheet") and el.get("name"):
            rid = next(v for k, v in el.attrib.items() if k.endswith("id"))
            sheets.append((el.attrib["name"], wb_rels[rid]))

    sheet_codes, data_target, ticket_target, ticket_idx = [], "", "", 2
    for idx, (sname, starget) in enumerate(sheets):
        sxml = parts[starget].decode("utf-8")
        m = re.search(r'<sheetPr\b[^>]*codeName="([^"]+)"', sxml)
        sheet_codes.append(m.group(1) if m else f"Sheet{idx + 1}")
        if sname == "支票明细":
            data_target = starget
        elif sname == "划拨进账单":
            ticket_target, ticket_idx = starget, idx

    ct_xml = parts["[Content_Types].xml"].decode("utf-8")
    ct_xml = re.sub(r'(<Override\b[^>]*PartName="/xl/workbook\.xml"[^>]*ContentType=")[^"]*(")', r"\1application/vnd.ms-excel.sheet.macroEnabled.main+xml\2", ct_xml)
    ct_xml = re.sub(r'(<Override\b[^>]*ContentType=")[^"]*("[^>]*PartName="/xl/workbook\.xml")', r"\1application/vnd.ms-excel.sheet.macroEnabled.main+xml\2", ct_xml)
    if "/xl/vbaProject.bin" not in ct_xml:
        ct_xml = ct_xml.replace("</Types>", '<Override PartName="/xl/vbaProject.bin" ContentType="application/vnd.ms-office.vbaProject"/></Types>')
    parts["[Content_Types].xml"] = ct_xml.encode("utf-8")

    if "relationships/vbaProject" not in wb_rels_xml:
        max_rid = max([int(x) for x in re.findall(r'\bId="rId(\d+)"', wb_rels_xml)] or [0])
        wb_rels_xml = wb_rels_xml.replace("</Relationships>", f'<Relationship Id="rId{max_rid + 1}" Type="http://schemas.microsoft.com/office/2006/relationships/vbaProject" Target="vbaProject.bin"/></Relationships>')
        parts["xl/_rels/workbook.xml.rels"] = wb_rels_xml.encode("utf-8")

    m_pr = re.search(r"<workbookPr\b[^>]*>", wb_xml)
    if m_pr and "codeName=" not in m_pr.group(0):
        wb_xml = wb_xml.replace(m_pr.group(0), m_pr.group(0).replace("<workbookPr", '<workbookPr codeName="ThisWorkbook"', 1), 1)
    found_pa = False
    def _fix_dn(m: re.Match) -> str:
        nonlocal found_pa
        if 'name="_xlnm.Print_Area"' in m.group(1) and f'localSheetId="{ticket_idx}"' in m.group(1):
            found_pa = True
            return f"<definedName{m.group(1)}>'划拨进账单'!$A$1:$W$9</definedName>"
        return m.group(0)
    wb_xml = re.sub(r"<definedName\b([^>]*)>(.*?)</definedName>", _fix_dn, wb_xml, flags=re.S)
    if not found_pa and "</definedNames>" in wb_xml:
        wb_xml = wb_xml.replace("</definedNames>", f'<definedName name="_xlnm.Print_Area" localSheetId="{ticket_idx}">\'划拨进账单\'!$A$1:$W$9</definedName></definedNames>')
    parts["xl/workbook.xml"] = wb_xml.encode("utf-8")

    txml = parts[ticket_target].decode("utf-8")
    if "<pageSetUpPr" in txml:
        txml = re.sub(r"<pageSetUpPr\b[^>]*/?>", lambda m: re.sub(r'fitToPage="[^"]*"', 'fitToPage="1"', m.group(0)) if "fitToPage=" in m.group(0) else m.group(0).replace("<pageSetUpPr", '<pageSetUpPr fitToPage="1"', 1), txml, count=1)
    elif re.search(r"<sheetPr\b[^>]*/>", txml):
        txml = re.sub(r"<sheetPr(\b[^>]*)/>", r'<sheetPr\1><pageSetUpPr fitToPage="1"/></sheetPr>', txml, count=1)
    elif "</sheetPr>" in txml:
        txml = txml.replace("</sheetPr>", '<pageSetUpPr fitToPage="1"/></sheetPr>', 1)
    parts[ticket_target] = txml.encode("utf-8")

    d_rels_part = f"{data_target.rsplit('/', 1)[0]}/_rels/{data_target.rsplit('/', 1)[1]}.rels"
    d_targets = [_norm_rel(data_target, el.attrib["Target"]) for el in ET.fromstring(parts[d_rels_part].decode("utf-8"))] if d_rels_part in parts else list(parts)
    for p in [t for t in d_targets if t.lower().endswith(".vml") and t in parts]:
        def _fix_btn(m: re.Match) -> str:
            s = m.group(0)
            if 'ObjectType="Button"' not in s:
                return s
            if re.search(r"<x:FmlaMacro\b", s):
                return re.sub(r"<x:FmlaMacro\b(?:\s*/>|>[^<]*</x:FmlaMacro>)", f"<x:FmlaMacro>{MACRO_REF}</x:FmlaMacro>", s)
            return s.replace("</x:ClientData>", f"<x:FmlaMacro>{MACRO_REF}</x:FmlaMacro></x:ClientData>", 1)
        parts[p] = re.sub(r"<v:shape\b.*?</v:shape>", _fix_btn, parts[p].decode("utf-8"), flags=re.S).encode("utf-8")
    for p in [t for t in d_targets if "/drawings/drawing" in t and t.endswith(".xml") and t in parts]:
        parts[p] = re.sub(r"<(?:\w+:)?(?:twoCellAnchor|oneCellAnchor)\b.*?</(?:\w+:)?(?:twoCellAnchor|oneCellAnchor)>",
                          lambda m: re.sub(r'\bmacro="[^"]*"', f'macro="{MACRO_REF}"', m.group(0)) if "打印" in m.group(0) else m.group(0),
                          parts[p].decode("utf-8"), flags=re.S).encode("utf-8")

    parts["xl/vbaProject.bin"] = _build_vba_project(wb_code, sheet_codes)
    with zipfile.ZipFile(out_file, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, content in parts.items():
            zout.writestr(name, content)
    return out_file


if __name__ == "__main__":
    solve(sys.argv[1] if len(sys.argv) > 1 else "/workspace/input", sys.argv[2] if len(sys.argv) > 2 else "/workspace/output")
