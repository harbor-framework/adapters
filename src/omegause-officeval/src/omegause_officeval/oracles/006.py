"""Transcribe the released exam into its Word template, with editable equations."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import re

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
import pypdfium2 as pdfium


TITLE = "2026 年 3 月 17 日高中数学作业"
HEADINGS = {1: "单选题", 11: "多选题", 15: "填空题", 18: "解答题"}
QUESTIONS = (
    (r"已知集合 $A=\suchthat{x}{\log_2(x−1)<2}$，$B=\suchthat{x}{x^2−5x+6≤0}$，则 $A∩B=$（    ）",
     ("$(1,5)$", "$(2,3)$", "$[2,3]$", r"$\delim{(}{]}{1,2}∪\delim{[}{)}{3,5}$")),
    (r"函数 $f(x)=a^x$（$a>0,a≠1$）的图象经过点 $(2,9)$，则 $f(−1)+\log_a27=$（    ）",
     (r"$\frac{4}{3}$", r"$\frac{10}{3}$", "$4$", r"$\frac{28}{3}$")),
    (r"已知 $\sin α=\frac{3}{5}$，且 $α∈(\frac{π}{2},π)$，则 $\cos(α+\frac{π}{3})=$（    ）",
     (r"$−\frac{4+3\sqrt{3}}{10}$", r"$\frac{4−3\sqrt{3}}{10}$",
      r"$\frac{3\sqrt{3}−4}{10}$", r"$\frac{4+3\sqrt{3}}{10}$")),
    (r"等差数列 $\{a_n\}$ 中，$a_1=3$，$a_8=24$，则 $S_{10}=$（    ）",
     ("$135$", "$150$", "$160$", "$165$")),
    ("圆 $C:x^2+y^2−4x+2y−4=0$ 的圆心到直线 $3x−4y+1=0$ 的距离为（    ）",
     (r"$\frac{7}{5}$", "$2$", r"$\frac{11}{5}$", "$3$")),
    ("袋中有 3 个红球、2 个蓝球、1 个白球，除颜色外完全相同。从中任取 2 个球，恰好取到 1 个红球和 1 个蓝球的概率为（    ）",
     tuple(r"$\frac{"+n+"}{"+d+"}$" for n,d in (("1","5"),("2","5"),("1","2"),("3","5")))),
    ("若不等式 $x^2−2mx+4>0$ 对一切 $x∈ℝ$ 恒成立，则 $m$ 的取值范围是（    ）",
     ("$(−2,2)$", "$[−2,2]$", "$(−∞,−2)∪(2,+∞)$", "$ℝ$")),
    ("在正方体 $ABCD−A_1B_1C_1D_1$ 中，若 $AB=1$，则异面直线 $AB_1$ 与 $CD_1$ 所成的角为（    ）",
     ("$30°$", "$45°$", "$90°$", "$120°$")),
    ("函数 $f(x)=x^3−3x$ 在区间 $[−2,2]$ 上的最大值为（    ）",
     ("$0$", "$2$", "$4$", "$6$")),
    ("如图，抛物线 $y=x^2−2x−3$ 与 $x$ 轴交于 $A,B$ 两点，点 $B$ 在点 $A$ 的右侧，$P$ 为抛物线顶点，则 $△ABP$ 的面积为（    ）",
     ("$4$", "$6$", "$7$", "$8$")),
    ("下列函数在 $(0,+∞)$ 上单调递增的是（    ）",
     (r"$y=\ln x$", r"$y=x+\frac{1}{x}$", "$y=x^2$", "$y=2^x$")),
    (r"已知等比数列 $\{a_n\}$ 满足 $a_1=2$、$a_3=18$，且公比 $q>0$。下列结论正确的是（    ）",
     ("$q=3$", "$a_5=162$", "$S_4=80$", "$a_2+a_4=48$")),
    (r"直线 $y=kx+1$ 与圆 $x^2+y^2=\frac{1}{4}$ 有两个不同交点。下列 $k$ 的取值可行的是（    ）",
     ("$0$", "$1$", "$2$", "$−3$")),
    ("同时掷两枚质地均匀的骰子，设事件 $A$ 为“点数和为 7”，事件 $B$ 为“至少一枚骰子点数为 6”，事件 $C$ 为“两枚骰子的点数相同”。下列说法正确的是（    ）",
     (r"$P(A)=\frac{1}{6}$", r"$P(B)=\frac{11}{36}$", "$A$ 与 $C$ 互斥", "$A$ 与 $B$ 相互独立")),
    (r"函数 $f(x)=\sqrt{x−1}+\frac{1}{3−x}$ 的定义域为________________。", ()),
    (r"已知 $\tan α=2$，则 $\sin 2α=$________________。", ()),
    (r"若双曲线 $\frac{x^2}{a^2}−\frac{y^2}{9}=1$（$a>0$）的一条渐近线方程为 $y=\frac{3}{2}x$，则 $a=$________________。", ()),
    (r"已知数列 $\{a_n\}$ 满足 $a_1=1$，$a_{n+1}=2a_n+1$（$n∈ℕ^★$）。",
     (r"证明数列 $\{a_n+1\}$ 是等比数列；", "求 $a_n$ 及前 $n$ 项和 $S_n$。")),
    ("如图，在等腰三角形 $ABC$ 中，$AB=AC=5$，$BC=6$，$D$ 为 $BC$ 的中点，点 $E$ 在 $AD$ 上且 $DE=1$。过 $E$ 作 $MN∥BC$，分别交 $AB,AC$ 于 $M,N$。",
     ("求 $AD$ 的长；", "求 $MN$ 的长；", "求 $△AMN$ 的面积。")),
    (r"已知椭圆 $C:\frac{x^2}{4}+y^2=1$，直线 $l:y=x+m$。",
     ("求直线 $l$ 与椭圆 $C$ 相切时 $m$ 的值；", "当 $m=1$ 时，求直线 $l$ 被椭圆 $C$ 截得的弦长。")),
    ("已知函数 $f(x)=x^3−3ax+2$ 在 $x=1$ 处取得极小值。",
     ("求实数 $a$ 的值；", "求 $f(x)$ 在区间 $[−2,3]$ 上的最大值与最小值。")),
)


ANSWERS = (
    ("$A$ 中 $1<x<5$，$B$ 中 $2≤x≤3$，所以 $A∩B=[2,3]$。故选 C。",),
    (r"由 $a^2=9$ 且 $a>0$ 得 $a=3$。于是 $f(−1)=3^{−1}=\frac{1}{3}$，$\log_3 27=3$，所求为 $\frac{10}{3}$。故选 B。",),
    (r"$α$ 在第二象限，故 $\cos α=−\frac{4}{5}$。于是 $\cos(α+\frac{π}{3})=\cos α\cos\frac{π}{3}−\sin α\sin\frac{π}{3}=−\frac{2}{5}−\frac{3\sqrt{3}}{10}=−\frac{4+3\sqrt{3}}{10}$。故选 A。",),
    (r"由 $a_8=a_1+7d=24$ 得 $d=3$，所以 $a_{10}=30$，$S_{10}=\frac{10(3+30)}{2}=165$。故选 D。",),
    (r"圆心为 $(2,−1)$，其到直线的距离为 $\frac{\abs{3·2−4(−1)+1}}{\sqrt{3^2+(−4)^2}}=\frac{11}{5}$。故选 C。",),
    (r"样本总数为 $\binom{6}{2}=15$，符合条件的取法有 $3×2=6$ 种，概率为 $\frac{6}{15}=\frac{2}{5}$。故选 B。",),
    ("二次函数开口向上，且恒大于 0，需判别式 $Δ=(−2m)^2−16<0$，即 $−2<m<2$。故选 A。",),
    (r"取坐标 $A(0,0,0),B_1(1,0,1),C(1,1,0),D_1(0,1,1)$，则 $\vec{AB_1}=(1,0,1),\vec{CD_1}=(−1,0,1)$，数量积为 0，故夹角为 $90°$。故选 C。",),
    ("$f′(x)=3x^2−3$，临界点为 $x=±1$。比较 $f(−2)=−2$、$f(−1)=2$、$f(1)=−2$、$f(2)=2$，最大值为 2。故选 B。",),
    (r"抛物线与 $x$ 轴交点为 $A(−1,0),B(3,0)$，顶点为 $P(1,−4)$。所以 $AB=4$，点 $P$ 到 $x$ 轴的距离为 4，面积为 $\frac{1}{2}·4·4=8$。故选 D。",),
    (r"$\ln x$、$x^2$、$2^x$ 均在 $(0,+∞)$ 上单调递增；$x+\frac{1}{x}$ 在该区间内不是单调递增。故选 ACD。",),
    ("由 $a_3=a_1q^2$ 得 $18=2q^2$，又 $q>0$，故 $q=3$。于是 $a_5=2·3^4=162$，$S_4=2(1+3+9+27)=80$，$a_2+a_4=6+54=60$。故选 ABC。",),
    (r"圆心到直线 $kx−y+1=0$ 的距离为 $\frac{1}{\sqrt{k^2+1}}$。有两个不同交点需 $\frac{1}{\sqrt{k^2+1}}<\frac{1}{2}$，即 $\abs{k}>\sqrt{3}$。可行的是 2 和 $−3$。故选 CD。",),
    (r"点数和为 7 共有 6 种，故 $P(A)=\frac{1}{6}$；至少一枚为 6 共有 11 种，故 $P(B)=\frac{11}{36}$；事件 $A$ 与 $C$ 不可能同时发生，故互斥；$P(A∩B)=\frac{2}{36}=\frac{1}{18}≠P(A)P(B)$，故 $A$ 与 $B$ 不独立。故选 ABC。",),
    (r"根式要求 $x−1≥0$，分母要求 $x≠3$，故定义域为 $\delim{[}{)}{1,3}∪(3,+∞)$。",),
    (r"$\sin 2α=\frac{2\tan α}{1+\tan^2 α}=\frac{4}{5}$。",),
    (r"双曲线的渐近线为 $y=±\frac{3}{a}x$，由 $\frac{3}{a}=\frac{3}{2}$ 得 $a=2$。",),
    (r"因为 $a_{n+1}+1=2a_n+2=2(a_n+1)$，且 $a_1+1=2$，所以 $\{a_n+1\}$ 是首项为 2、公比为 2 的等比数列。",
     r"由上知 $a_n+1=2^n$，所以 $a_n=2^n−1$。因此 $S_n=\sum{k=1}{n}{(2^k−1)}=(2^{n+1}−2)−n=2^{n+1}−n−2$。"),
    (r"因为 $AB=AC$，$D$ 为 $BC$ 中点，所以 $AD⊥BC$，$BD=3$。由勾股定理得 $AD=\sqrt{5^2−3^2}=4$。",
     r"$DE=1$，故 $AE=AD−DE=3$。又 $MN∥BC$，所以 $△AMN∼△ABC$，相似比为 $\frac{AE}{AD}=\frac{3}{4}$，故 $MN=\frac{3}{4}·6=\frac{9}{2}$。",
     r"$S_{△ABC}=\frac{1}{2}·6·4=12$，面积比为相似比的平方，故 $S_{△AMN}=12·(\frac{3}{4})^2=\frac{27}{4}$。"),
    (r"联立 $y=x+m$ 与 $\frac{x^2}{4}+y^2=1$，得 $5x^2+8mx+4m^2−4=0$。相切时判别式为 0，即 $64m^2−20(4m^2−4)=0$，得 $m=±\sqrt{5}$。",
     r"当 $m=1$ 时，方程为 $5x^2+8x=0$，交点横坐标为 0 与 $−\frac{8}{5}$，对应纵坐标为 1 与 $−\frac{3}{5}$。弦长为 $\sqrt{(\frac{8}{5})^2+(\frac{8}{5})^2}=\frac{8\sqrt{2}}{5}$。"),
    ("$f′(x)=3x^2−3a$。在 $x=1$ 处取得极小值，故 $f′(1)=0$，得 $a=1$。此时 $f″(1)=6>0$，条件满足。",
     "$f(x)=x^3−3x+2$，$f′(x)=3x^2−3$，临界点为 $x=−1,1$。比较 $f(−2)=0$、$f(−1)=4$、$f(1)=0$、$f(3)=20$。因此最大值为 20，最小值为 0。"),
)


def xml(tag, **attrs):
    element = OxmlElement(tag)
    namespace = tag.split(":", 1)[0]
    for key, val in attrs.items():
        element.set(qn(f"{namespace}:{key}"), val)
    return element


def math_run(text, plain=False):
    run = xml("m:r")
    if plain:
        properties = xml("m:rPr")
        properties.append(xml("m:sty", val="p"))
        run.append(properties)
    label = xml("m:t")
    if text == " ":
        label.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    label.text = text
    run.append(label)
    return run


def math_node(tag, **children):
    node = xml(f"m:{tag}")
    for name, values in children.items():
        container = xml(f"m:{name}")
        container.extend(values)
        node.append(container)
    return node


class Equation:
    """Parse the small set of structural operators used in this transcription."""

    def __init__(self, expression):
        self.tokens = re.findall(r"\\[a-z]+|\\.|.", expression)
        self.offset = 0

    def take(self):
        token = self.tokens[self.offset]
        self.offset += 1
        return token

    def argument(self):
        token = self.take()
        if token == "{":
            return self.sequence(until="}")
        return [self.atom(token)]

    def delimiter(self, begin, end, groups, separator=None):
        node = math_node("d", e=groups[0])
        props = xml("m:dPr")
        props.append(xml("m:begChr", val=begin))
        if separator:
            props.append(xml("m:sepChr", val=separator))
        props.append(xml("m:endChr", val=end))
        node.insert(0, props)
        for parts in groups[1:]:
            extra = xml("m:e")
            extra.extend(parts)
            node.append(extra)
        return node

    def delimiter_character(self):
        assert self.take() == "{"
        value = self.take()
        assert self.take() == "}"
        return value

    def atom(self, token):
        pairs = {"(": ")", "[": "]", r"\{": r"\}"}
        if token in pairs:
            end = pairs[token]
            return self.delimiter(token[-1], end[-1], [self.sequence(until=end)])
        if token == r"\delim":
            start, end = self.delimiter_character(), self.delimiter_character()
            return self.delimiter(start, end, [self.argument()])
        if token == r"\abs":
            return self.delimiter("|", "|", [self.argument()])
        if token == r"\suchthat":
            return self.delimiter("{", "}", [self.argument(), self.argument()], "|")
        if token == "★":
            label = math_run("∗", plain=True)
            label[0].insert(0, xml("m:lit", val="1"))
            return label
        if token == r"\frac":
            return math_node("f", num=self.argument(), den=self.argument())
        if token == r"\sqrt":
            rad = math_node("rad", deg=[], e=self.argument())
            prop = xml("m:radPr")
            prop.append(xml("m:degHide", val="1"))
            rad.insert(0, prop)
            return rad
        if token == r"\binom":
            matrix = math_node("eqArr", e=self.argument())
            extra = xml("m:e")
            extra.extend(self.argument())
            matrix.append(extra)
            return math_node("d", e=[matrix])
        if token == r"\vec":
            accent = math_node("acc", e=self.argument())
            prop = xml("m:accPr")
            prop.append(xml("m:chr", val="⃗"))
            accent.insert(0, prop)
            return accent
        if token == r"\sum":
            node = math_node("nary", sub=self.argument(), sup=self.argument(), e=self.argument())
            prop = xml("m:naryPr")
            prop.append(xml("m:chr", val="∑"))
            node.insert(0, prop)
            return node
        if token in (r"\ln", r"\log", r"\sin", r"\cos", r"\tan"):
            return math_run(token[1:], plain=True)
        if token.startswith("\\"):
            raise ValueError(f"Unknown expression token {token}")
        return math_run(token)

    def sequence(self, until=None):
        values = []
        while self.offset < len(self.tokens):
            token = self.take()
            if token == until:
                return values
            if token in "^_":
                script = "sup" if token == "^" else "sub"
                values.append(math_node("sSup" if script == "sup" else "sSub",
                                        e=[values.pop()], **{script: self.argument()}))
            else:
                values.append(self.atom(token))
        if until is not None:
            raise ValueError(f"Unclosed equation group, expected {until}")
        return values


def styled_run(paragraph, text, size=10.5, bold=False, east_asia="宋体"):
    run = paragraph.add_run(text)
    run.font.name = "Times New Roman"
    run.font.size = Pt(size)
    run.bold = bold
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), east_asia)
    return run


def write_text(paragraph, source):
    for index, part in enumerate(source.split("$")):
        if not part:
            continue
        if index % 2:
            equation = xml("m:oMath")
            ends_in_equal = part.endswith("=")
            equation.extend(Equation(part[:-1] if ends_in_equal else part).sequence())
            paragraph._element.append(equation)
            if ends_in_equal:
                styled_run(paragraph, "=")
        else:
            styled_run(paragraph, part)


def template_paragraph(doc, props):
    paragraph = doc.add_paragraph()
    paragraph._p.insert(0, deepcopy(props))
    return paragraph


def crop_diagram(pdf, page_index, rect):
    page = pdf[page_index]
    try:
        width, height = page.get_size()
        left, top, right, bottom = rect
        bitmap = page.render(scale=4, crop=(left, height-bottom, width-right, top))
        try:
            png = BytesIO()
            bitmap.to_pil().save(png, format="PNG")
            png.seek(0)
            return png
        finally:
            bitmap.close()
    finally:
        page.close()


def main():
    source = Path("/workspace/input")
    destination = Path("/workspace/output")
    source_pdf, = source.glob("*.pdf")
    template, = source.glob("*.docx")
    doc = Document(template)
    title_props = deepcopy(doc.paragraphs[0]._p.pPr)
    info_props = deepcopy(doc.paragraphs[1]._p.pPr)
    heading_props = deepcopy(doc.paragraphs[4]._p.pPr)
    body_props = deepcopy(doc.paragraphs[6]._p.pPr)
    for paragraph in doc.paragraphs:
        paragraph._element.getparent().remove(paragraph._element)

    title = template_paragraph(doc, title_props)
    styled_run(title, TITLE, size=18, bold=True, east_asia="黑体")
    info = template_paragraph(doc, info_props)
    styled_run(info,"学校：__________  姓名：__________  班级：__________  考号：__________",bold=True)
    info.paragraph_format.space_after = Pt(10)

    def paragraph(text, indent=0, keep=False):
        p = template_paragraph(doc, body_props)
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.left_indent = Pt(indent)
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.keep_with_next = keep
        p.paragraph_format.keep_together = True
        write_text(p, text)
        return p

    with pdfium.PdfDocument(source_pdf) as pdf:
        figures = {10: (1,(245,109,370,224)), 19: (2,(235,168,386,278))}
        for number, (stem, parts) in enumerate(QUESTIONS,1):
            if number in HEADINGS:
                h = template_paragraph(doc,heading_props)
                styled_run(h,HEADINGS[number],bold=True)
                h.paragraph_format.keep_with_next = True
                if number == 18:
                    h.paragraph_format.page_break_before = True
            question = paragraph(f"{number}．{stem}", keep=bool(parts))
            if number == 10:
                question.paragraph_format.page_break_before = True
            if number in figures:
                p = paragraph("",keep=True)
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                page, rect = figures[number]
                p.add_run().add_picture(crop_diagram(pdf,page,rect),width=Pt(rect[2]-rect[0]))
            if number < 15:
                ncols = 2 if number in (3,7,14) else 4
                for start in range(0, len(parts), ncols):
                    p=paragraph("",indent=21,keep=start+ncols<len(parts))
                    for tab in range(1,ncols):
                        p.paragraph_format.tab_stops.add_tab_stop(Pt(tab*(125 if ncols==4 else 250)))
                    write_text(p,"\t".join(f"{'ABCD'[i]}．{parts[i]}" for i in range(start,start+ncols)))
            elif number >= 18:
                for i, part in enumerate(parts,1):
                    paragraph(f"（{i}）{part}",indent=21,keep=i<len(parts))

    # Include the solutions from the PDF as a separate editable section.
    doc.add_section(WD_SECTION.NEW_PAGE)
    key_title = template_paragraph(doc, title_props)
    key_title.paragraph_format.keep_with_next = True
    styled_run(key_title, f"《{TITLE}》参考答案", size=18, bold=True, east_asia="黑体")
    paragraph("1 C　2 B　3 A　4 D　5 C　6 B　7 A　8 C　9 B　10 D")
    paragraph(r"11 ACD　12 ABC　13 CD　14 ABC　15 $\delim{[}{)}{1,3}∪(3,+∞)$　16 $\frac{4}{5}$　17 $2$")
    for number, parts in enumerate(ANSWERS,1):
        for index, part in enumerate(parts,1):
            head=f"{number}．" if index==1 else ""
            label=f"（{index}）" if len(parts)>1 else ""
            paragraph(f"{head}{label}{part}", indent=0 if index==1 else 21,keep=index<len(parts))

    destination.mkdir(parents=True, exist_ok=True)
    doc.save(destination / f"{source_pdf.stem}.docx")


if __name__ == "__main__":
    main()
