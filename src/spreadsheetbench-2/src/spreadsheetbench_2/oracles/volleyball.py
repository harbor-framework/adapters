"""Match the requested progression sheet name while retaining native Excel objects."""

from zipfile import ZipFile


def copy_reference(source, destination):
    # The released workbook's trailing space occurs in the sheet name and the
    # application properties. Rebuilding it with openpyxl would drop the slicers.
    edits = {
        "xl/workbook.xml": (b'name="Game Progression "', b'name="Game Progression"'),
        "docProps/app.xml": (b">Game Progression </", b">Game Progression</"),
    }
    with ZipFile(source) as original, ZipFile(destination, "w") as output:
        if not edits.keys() <= set(original.namelist()):
            raise ValueError("The volleyball reference is missing a workbook property part")
        for entry in original.infolist():
            data = original.read(entry)
            edit = edits.get(entry.filename)
            if edit is not None:
                previous, expected = edit
                if data.count(previous) != 1:
                    raise ValueError(f"Unexpected progression sheet name in {entry.filename}")
                data = data.replace(previous, expected, 1)
            output.writestr(entry, data)
