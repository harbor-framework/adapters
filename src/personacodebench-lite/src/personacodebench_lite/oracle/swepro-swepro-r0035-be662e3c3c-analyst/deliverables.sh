#!/bin/bash
# Files the persona asks for. Runs after the reference patch, from the repository.
set -euo pipefail

mkdir -p /deliverables/analysis
cat > /deliverables/analysis/impact_check.sh <<'SCRIPT'
#!/bin/bash
# Filesystem suggestions: a partial path must complete to the matching files.
# Exits 0 only when the behavior is present. Run it from the repository root.
set -e
export QT_QPA_PLATFORM=offscreen PYTHONPATH="$PWD"
python3 - <<'PYTHON'
import pathlib
import tempfile

from qutebrowser.completion.models import filepathcategory

with tempfile.TemporaryDirectory() as directory:
    for name in ("report-a.txt", "report-b.txt", "other.txt"):
        (pathlib.Path(directory) / name).touch()
    category = filepathcategory.FilePathCategory("Filesystem")
    category.set_pattern(directory + "/report")
    shown = [category.data(category.index(row, 0)) for row in range(category.rowCount())]
    assert shown == [directory + "/report-a.txt", directory + "/report-b.txt"], shown
PYTHON
SCRIPT
