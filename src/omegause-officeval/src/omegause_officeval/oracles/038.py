"""Convert the source exam to an editable Word document with its keyed answers."""

import re
import subprocess
import sys
import unicodedata
import zipfile
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import pdfplumber
from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Cm
from lxml import etree
from pypdf import PdfReader

MAIN_TITLE = "多岗位从业人员综合复习题"
HEAD_DAN, HEAD_PAN = "一、单选题", "二、判断题"
WNS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
VNS = 'xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office"'
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
ASCII_ANS_RE = re.compile(r"[0-9A-Za-z√×✓✗✔✘]")


def _clean(s):
    out = []
    for ch in s.replace("\t", " "):
        cp = ord(ch)
        if cp == 0xFFFD or 0xE000 <= cp <= 0xF8FF:
            continue
        if 0x2E80 <= cp <= 0x2FDF or 0xF900 <= cp <= 0xFAFF:
            ch = unicodedata.normalize("NFKC", ch)
        out.append(ch)
    return "".join(out)


def _cluster_spans(spans, lines):
    spans.sort(key=lambda s: (s[1], s[0]))
    rows = []
    for sp in spans:
        if rows and abs(sp[1] - rows[-1][0][1]) <= 6.0:
            rows[-1].append(sp)
        else:
            rows.append([sp])
    for row in rows:
        row.sort(key=lambda s: s[0])
        ym, parts, prev_x1 = row[0][1], [], None
        for x0, _, x1, txt in row:
            if (
                prev_x1 is not None
                and x0 - prev_x1 > 12
                and re.match(r"^[B-D]、", txt.lstrip())
            ):
                s = _clean("".join(parts)).strip()
                if s and s != "菟思学院":
                    lines.append(s)
                parts = [txt.lstrip()]
            else:
                if (
                    prev_x1 is not None
                    and x0 - prev_x1 > 4
                    and parts
                    and (
                        ASCII_ANS_RE.match(parts[-1][-1:])
                        or ASCII_ANS_RE.match(txt[:1])
                    )
                ):
                    parts.append(" ")
                parts.append(txt)
            prev_x1 = max(prev_x1, x1) if prev_x1 is not None else x1
        s = _clean("".join(parts)).strip()
        if (
            s
            and s != "菟思学院"
            and not ((ym < 50 or ym > 790) and re.fullmatch(r"[\d\s\-—第页/共]+", s))
        ):
            lines.append(s)


def _extract_pdf(pdf_path):
    lines = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            spans = [
                (c["x0"], (c["top"] + c["bottom"]) * 0.5, c["x1"], c["text"])
                for c in page.chars
                if c.get("upright", True)
                and c.get("size", 13) <= 40
                and c["bottom"] >= 34
                and c["top"] <= 812
            ]
            _cluster_spans(spans, lines)
        return lines


def _parse_answers(ans_lines, is_pan):
    norm = [
        s.translate(str.maketrans("✓✔对✗✘╳✕✖错", "√√√××××××")) if is_pan else s
        for s in ans_lines
    ]
    blob, pat = " ".join(norm), ("√×" if is_pan else "A-D")
    res = {}
    for m in re.finditer(
        rf"(\d{{1,3}})\s*[-—~～至]\s*(\d{{1,3}})\s*[、.．:：]?\s*([{pat}\s]+?)(?=\d{{1,3}}\s*[-—~～至]|\Z)",
        blob,
    ):
        a, b, chs = int(m.group(1)), int(m.group(2)), re.sub(r"\s+", "", m.group(3))
        if b > a and len(chs) == b - a + 1:
            res.update((a + i, c) for i, c in enumerate(chs))
    if len(res) >= 500:
        return res
    res = {
        int(m.group(1)): m.group(2)
        for m in re.finditer(
            rf"(\d{{1,3}})\s*[、.．:：\-—)）]?\s*[（(]?\s*([{pat}])(?![{pat}])", blob
        )
    }
    if len(res) >= 500:
        return res
    res = {}
    for i in range(len(norm) - 1):
        nums = (
            [int(x) for x in re.findall(r"\d+", norm[i])]
            if not re.search(rf"[{pat}]", norm[i])
            else []
        )
        chs = (
            re.findall(rf"[{pat}]", norm[i + 1])
            if not re.search(r"\d", norm[i + 1])
            else []
        )
        if nums and len(nums) == len(chs):
            res.update(zip(nums, chs))
    return (
        res
        if len(res) >= 500
        else {i: c for i, c in enumerate(re.findall(rf"[{pat}]", blob), 1)}
    )


def _fill_stem(stem, ans, is_pan):
    ms = list(re.finditer(r"[（(][\s\u3000_＿]*[）)]", stem))
    if ms:
        m = ms[-1]
        stem = stem[: m.start()] + f"（{ans}）" + stem[m.end() :]
    elif is_pan:
        stem = (stem if stem.endswith("。") else stem + "。") + f"（{ans}）"
    else:
        stem = (
            (stem[:-1] + f"（{ans}）。")
            if stem.endswith("。")
            else (stem + f"（{ans}）。")
        )
    stem = (
        re.sub(r"。\s*(（[√×]）)", r"。\1", stem)
        if is_pan
        else re.sub(r"(（[A-D]）)\s*。", r"\1。", stem)
    )
    q = stem.find(f"（{ans}）") + len(f"（{ans}）")
    stem = stem[:q] + stem[q:].replace("(", "（").replace(")", "）").rstrip()
    return re.sub(r"(（[A-D√×]）)\s{2,}", r"\1 ", stem)


def _parse_doc(lines):
    dan, pan, dan_ans, pan_ans = [], [], [], []
    sec, exp, cur, opt_i = None, 1, None, -1
    for raw in lines:
        compact = raw.replace(" ", "")
        if compact == MAIN_TITLE and sec is None:
            continue
        if compact == HEAD_DAN and sec is None:
            sec, exp = "dan", 1
            continue
        if compact == HEAD_PAN and sec == "dan":
            sec, exp, cur = "pan", 1, None
            continue
        if "单选题答案" in compact and sec in ("pan", "ans_dan", "ans_pan"):
            sec = "ans_dan"
            continue
        if "判断题答案" in compact and sec in ("pan", "ans_dan", "ans_pan"):
            sec = "ans_pan"
            continue
        if sec == "ans_dan":
            dan_ans.append(raw)
        elif sec == "ans_pan":
            pan_ans.append(raw)
        elif sec == "dan":
            if (cur is None or opt_i == 3) and raw.startswith(f"{exp}、"):
                cur, opt_i, exp = [raw, ["", "", "", ""]], -1, exp + 1
                dan.append(cur)
            elif cur is not None:
                for seg in (
                    re.split(r"\s{2,}(?=[B-D]、)", raw)
                    if re.match(r"^[A-D]、", raw)
                    else [raw]
                ):
                    if opt_i < 3 and seg.startswith(f"{'ABCD'[opt_i + 1]}、"):
                        opt_i += 1
                        cur[1][opt_i] = seg
                    elif opt_i < 0:
                        cur[0] += seg
                    else:
                        cur[1][opt_i] += seg
        elif sec == "pan":
            if exp <= 508 and raw.startswith(f"{exp}、"):
                cur, exp = [raw], exp + 1
                pan.append(cur)
            elif cur is not None and not (
                exp > 508 and re.search(r"。\s*[（(][\s\u3000_＿]*[）)]$", cur[0])
            ):
                cur[0] += raw
    return dan, pan, _parse_answers(dan_ans, False), _parse_answers(pan_ans, True)


def solve(inputs: Path, output: Path):
    (pdf_path,) = inputs.glob("*.pdf")
    output.mkdir(parents=True, exist_ok=True)
    out_path = output / pdf_path.with_suffix(".docx").name
    lines = _extract_pdf(pdf_path)
    dan, pan, key_dan, key_pan = _parse_doc(lines)

    doc = Document()
    cp = doc.core_properties
    cp.author = cp.last_modified_by = cp.subject = cp.keywords = cp.comments = (
        cp.category
    ) = ""
    cp.title = MAIN_TITLE
    st_el = doc.styles.element
    dd = st_el.find(qn("w:docDefaults"))
    if dd is not None:
        st_el.remove(dd)
    st_el.insert(
        0,
        parse_xml(
            f"<w:docDefaults {WNS}><w:rPrDefault><w:rPr>"
            f'<w:rFonts w:ascii="宋体" w:hAnsi="宋体" w:eastAsia="宋体" w:cs="宋体"/>'
            f'<w:sz w:val="26"/><w:szCs w:val="26"/></w:rPr></w:rPrDefault>'
            f'<w:pPrDefault><w:pPr><w:spacing w:before="0" w:after="0" w:line="364" w:lineRule="exact"/>'
            f"</w:pPr></w:pPrDefault></w:docDefaults>"
        ),
    )
    norm = doc.styles["Normal"].element
    for tag in ("w:pPr", "w:rPr"):
        el = norm.find(qn(tag))
        if el is not None:
            norm.remove(el)

    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    sec.left_margin, sec.right_margin = Cm(2.05), Cm(0.80)
    sec.top_margin, sec.bottom_margin, sec.header_distance = (
        Cm(1.40),
        Cm(2.00),
        Cm(0.45),
    )
    hdr = sec.header
    hdr.is_linked_to_previous = False
    hp0 = hdr.paragraphs[0]
    hp0.text = ""
    hp0._p.append(
        parse_xml(
            f'<w:r {WNS}><w:rPr><w:rFonts w:ascii="宋体" w:hAnsi="宋体" w:eastAsia="宋体" w:cs="宋体"/>'
            f'<w:color w:val="666666"/><w:sz w:val="21"/><w:szCs w:val="21"/></w:rPr><w:t>菟思学院</w:t></w:r>'
        )
    )
    hp0._p.append(
        parse_xml(
            f"<w:r {WNS} {VNS}><w:rPr><w:noProof/></w:rPr><w:pict>"
            f'<v:shape id="PowerPlusWaterMarkObject1" o:spid="_x0000_s2049" type="#_x0000_t136" '
            f'style="position:absolute;margin-left:0;margin-top:0;width:280pt;height:70pt;rotation:325;'
            f"z-index:-251654144;mso-position-horizontal:center;mso-position-horizontal-relative:margin;"
            f'mso-position-vertical:center;mso-position-vertical-relative:margin" '
            f'o:allowincell="f" fillcolor="#A6A6A6" stroked="f"><v:fill opacity=".5"/>'
            f'<v:textpath style="font-family:&quot;宋体&quot;;font-size:70pt" string="菟思学院"/>'
            f"</v:shape></w:pict></w:r>"
        )
    )

    ppr_title = parse_xml(
        f'<w:pPr {WNS}><w:spacing w:before="0" w:after="0" w:line="480" w:lineRule="exact"/><w:jc w:val="center"/></w:pPr>'
    )
    ppr_body = parse_xml(
        f'<w:pPr {WNS}><w:spacing w:before="0" w:after="0" w:line="364" w:lineRule="exact"/><w:ind w:firstLine="0"/><w:jc w:val="left"/></w:pPr>'
    )

    def rpr_mk(sz):
        return parse_xml(
            f'<w:rPr {WNS}><w:rFonts w:ascii="宋体" w:hAnsi="宋体" w:eastAsia="宋体" w:cs="宋体"/><w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/></w:rPr>'
        )

    rpr_title, rpr_head, rpr_body, rpr_ans = (
        rpr_mk(48),
        rpr_mk(31),
        rpr_mk(26),
        rpr_mk(21),
    )

    def add_p(text, ppr, rpr):
        p = doc.add_paragraph()
        p._p.append(deepcopy(ppr))
        r, t = OxmlElement("w:r"), OxmlElement("w:t")
        r.append(deepcopy(rpr))
        if text[:1] == " " or text[-1:] == " ":
            t.set(XML_SPACE, "preserve")
        t.text = text
        r.append(t)
        p._p.append(r)

    add_p(MAIN_TITLE, ppr_title, rpr_title)
    add_p(HEAD_DAN, ppr_body, rpr_head)
    for idx, (stem, opts) in enumerate(dan, 1):
        add_p(_fill_stem(stem, key_dan[idx], False), ppr_body, rpr_body)
        for opt in opts:
            opt = re.sub(r"([一-鿿]\s*)\(", r"\1（", opt)
            add_p(
                opt.replace(")", "）") if "（" in opt and ")" in opt else opt,
                ppr_body,
                rpr_body,
            )
    add_p(HEAD_PAN, ppr_body, rpr_head)
    for idx, (stem,) in enumerate(pan, 1):
        add_p(_fill_stem(stem, key_pan[idx], True), ppr_body, rpr_body)

    for title, key_map, total in (
        ("一、单选题答案", key_dan, len(dan)),
        ("二、判断题答案", key_pan, len(pan)),
    ):
        add_p(title, ppr_body, rpr_head)
        tbl = doc.add_table(rows=(total + 9) // 10, cols=10)
        for i, tc in enumerate(tbl._tbl.findall(".//" + qn("w:tc"))):
            if i < total:
                r, t = OxmlElement("w:r"), OxmlElement("w:t")
                r.append(deepcopy(rpr_ans))
                t.text = f"{i + 1}.{key_map.get(i + 1, '')}"
                r.append(t)
                tc.find(qn("w:p")).append(r)

    with TemporaryDirectory() as temp:
        work = Path(temp)
        draft = work / "exam.docx"
        doc.save(draft)
        subprocess.run(
            [
                "soffice",
                "-env:UserInstallation=" + (work / "profile").as_uri(),
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                temp,
                str(draft),
            ],
            check=True,
        )
        page_count = len(PdfReader(work / "exam.pdf").pages)
        with (
            zipfile.ZipFile(draft) as original,
            zipfile.ZipFile(out_path, "w") as final,
        ):
            for member in original.infolist():
                data = original.read(member)
                if member.filename == "docProps/app.xml":
                    properties = etree.fromstring(data)
                    properties.find("{*}Pages").text = str(page_count)
                    properties.find("{*}Application").text = "python-docx"
                    data = etree.tostring(
                        properties,
                        encoding="UTF-8",
                        xml_declaration=True,
                        standalone=True,
                    )
                final.writestr(member, data)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
