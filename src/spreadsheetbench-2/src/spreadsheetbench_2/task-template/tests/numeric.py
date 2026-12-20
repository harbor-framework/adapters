import subprocess
import zipfile
from pathlib import Path

from evaluation import process_single_item

HERE = Path(__file__).resolve().parent


OFFICE_CANNOT_OPEN_EXIT = 65


def evaluate(record, output, tmp, office):
    # Preserve the upstream path: Debugging selects color/formula checks by filename.
    for key, filename in (
        ("spreadsheet_path", "input.xlsx"),
        ("golden_response_path", "golden.xlsx"),
    ):
        destination = tmp / record[key]
        destination.parent.mkdir(parents=True, exist_ok=True)
        office("recalc", HERE / filename, destination)
    if not zipfile.is_zipfile(output):
        return 0.0, {"reason": "Invalid XLSX"}
    try:
        office("recalc", output, tmp / f"{record['id']}_output.xlsx")
    except subprocess.CalledProcessError as exc:
        if exc.returncode == OFFICE_CANNOT_OPEN_EXIT:
            return 0.0, {"reason": "LibreOffice could not open the submitted workbook"}
        raise
    result, _ = process_single_item(record, str(tmp), str(tmp), {}, record["category"])
    return result["accuracy"], result
