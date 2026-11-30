"""Build an editable pie-of-pie chart from the categories in the supplied workbook."""

import sys
from copy import copy
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from lxml import etree
from openpyxl import load_workbook
from openpyxl.chart import Reference
from openpyxl.chart.axis import ChartLines
from openpyxl.chart.data_source import (
    AxDataSource,
    NumData,
    NumVal,
    StrData,
    StrRef,
    StrVal,
)
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.pie_chart import ProjectedPieChart


def solve(inputs, output):
    (source,) = inputs.glob("*.xlsx")
    book = load_workbook(source)
    data = book["Sheet1"]
    chart_sheet = book.create_sheet("Sheet2")
    combined_name = data["A1"].value
    share = data["B1"].value
    items = [(data[f"A{i}"].value, f"B{i}", data[f"B{i}"].value) for i in (2, 3)]
    for i in (5, 6, 7):
        items.append((data[f"B{i}"].value, f"$B$1*C{i}", share * data[f"C{i}"].value))
    for i, (name, formula, _) in enumerate(items, 1):
        data[f"E{i}"] = name
        data[f"F{i}"] = "=" + formula
        data[f"F{i}"].number_format = "0.##%"
        data[f"E{i}"].border = copy(data["A2"].border)
        data[f"F{i}"].border = copy(data["B2"].border)
    data.column_dimensions["E"].width = 16
    data.column_dimensions["F"].width = 12

    chart = ProjectedPieChart(splitType="pos", splitPos=3, secondPieSize=72)
    chart.serLines = ChartLines()
    chart.title = "产品构成与等级分布"
    chart.width, chart.height = 19, 11
    chart.legend = None
    chart.add_data(Reference(data, min_col=6, min_row=1, max_row=5))
    series = chart.series[0]
    series.cat = AxDataSource(
        strRef=StrRef(
            f="'Sheet1'!$E$1:$E$5",
            strCache=StrData(
                ptCount=5, pt=[StrVal(idx=i, v=row[0]) for i, row in enumerate(items)]
            ),
        )
    )
    series.val.numRef.numCache = NumData(
        formatCode="0.##%",
        ptCount=5,
        pt=[NumVal(idx=i, v=row[2]) for i, row in enumerate(items)],
    )
    series.dLbls = DataLabelList(
        showCatName=True, showPercent=True, numFmt="0.##%", separator=" "
    )
    chart_sheet.add_chart(chart, "B2")
    buffer = BytesIO()
    book.save(buffer)
    c = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    output.mkdir(parents=True, exist_ok=True)
    with ZipFile(buffer) as made, ZipFile(output / source.name, "w") as result:
        for member in made.infolist():
            xml = made.read(member)
            if member.filename == "xl/charts/chart1.xml":
                root = etree.fromstring(xml)
                labels = root.find(".//" + c + "dLbls")
                override = etree.Element(c + "dLbl")
                labels.insert(0, override)
                etree.SubElement(override, c + "idx", val=str(len(items)))
                rich = etree.SubElement(
                    etree.SubElement(override, c + "tx"), c + "rich"
                )
                etree.SubElement(rich, a + "bodyPr")
                etree.SubElement(rich, a + "lstStyle")
                run = etree.SubElement(etree.SubElement(rich, a + "p"), a + "r")
                etree.SubElement(run, a + "t").text = f"{combined_name} {share:.0%}"
                xml = etree.tostring(
                    root, encoding="UTF-8", xml_declaration=True, standalone=True
                )
            elif member.filename == "xl/worksheets/sheet1.xml":
                root = etree.fromstring(xml)
                for i, (_, _, value) in enumerate(items, 1):
                    root.find(f".//{{*}}c[@r='F{i}']/{{*}}v").text = str(value)
                xml = etree.tostring(
                    root, encoding="UTF-8", xml_declaration=True, standalone=True
                )
            result.writestr(member, xml)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
