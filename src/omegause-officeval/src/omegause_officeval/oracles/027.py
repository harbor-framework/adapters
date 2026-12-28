"""Reflow the pinned scan into A4 pages and add its reviewed OCR transcript."""

from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory

from scan027.scan_layout import solve as reflow
from scan027.scan_overlay import compose


FILENAME = "1200题题本错题集.pdf"
SOURCE_SHA256 = "4f9fda45ce601f9859a10f1d39d63e7cf50d5af2e4865dfb71911fda66e8028e"
ASSETS = Path(__file__).resolve().parent / "scan027/assets"


def solve(source=Path("/workspace/input") / FILENAME, output=Path("/workspace/output") / FILENAME):
    with source.open("rb") as original:
        if file_digest(original, "sha256").hexdigest() != SOURCE_SHA256:
            raise ValueError("The reviewed text layer requires the released OfficeVal 027 scan")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="officeval027-", dir=output.parent) as directory:
        raster = Path(directory) / "reflowed.pdf"
        searchable = Path(directory) / "searchable.pdf"
        reflow(str(source), str(raster))
        compose(raster, ASSETS / "transcript.json", ASSETS, searchable)
        searchable.replace(output)


if __name__ == "__main__":
    solve()
