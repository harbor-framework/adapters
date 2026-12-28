"""Build the three-column number-entry workbook shown in the released example."""

import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from pyopenvba import ExcelFile
from xlsxwriter import Workbook


SHEET_CODE = """Option Explicit

Private Sub Worksheet_Change(ByVal Target As Range)
    If Target.Areas.Count <> 1 Then Exit Sub
    If Target.Rows.Count <> 1 Or Target.Columns.Count <> 1 Then Exit Sub
    If Application.Intersect(Target, Me.Range("A:C")) Is Nothing Then Exit Sub
    If Target.HasFormula Then Exit Sub

    Dim entered As Variant
    entered = Target.Value
    Select Case VarType(entered)
        Case vbByte, vbInteger, vbLong, vbSingle, vbDouble, vbCurrency, vbDecimal
            ' A number was entered directly into a single cell.
        Case Else
            Exit Sub
    End Select

    Dim r As Long, c As Long
    r = Target.Row
    c = Target.Column
    If r Mod 2 = 1 Then
        If c < 3 Then
            c = c + 1
        Else
            r = r + 1
        End If
    Else
        If c > 1 Then
            c = c - 1
        Else
            r = r + 1
        End If
    End If

    If r <= Me.Rows.Count Then Me.Cells(r, c).Select
End Sub
"""


def make_vba_project():
    with TemporaryDirectory() as directory:
        project_file = Path(directory) / "project.xlsm"
        with ExcelFile.create_new(project_file) as template:
            template.set_module("Sheet1", SHEET_CODE.replace("\n", "\r\n"))
            template.save()
        with ZipFile(project_file) as project:
            return project.read("xl/vbaProject.bin")


def solve(in_dir=Path("/workspace/input"), out_dir=Path("/workspace/output")):
    example = in_dir / "image (3).png"
    if not example.is_file():
        raise FileNotFoundError(example)
    out_dir.mkdir(parents=True, exist_ok=True)

    project = BytesIO(make_vba_project())
    with Workbook(out_dir / "snake_input.xlsm") as book:
        book.add_vba_project(project, is_stream=True)
        book.set_vba_name("ThisWorkbook")
        sheet = book.add_worksheet("蛇形录入")
        sheet.set_vba_name("Sheet1")
        sheet.set_column("A:C", 12)
        entry = book.add_format({"border": 1, "align": "center", "valign": "vcenter"})
        for row in range(18):
            for col in range(3):
                sheet.write_blank(row, col, None, entry)
        sheet.set_selection("A1")


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
