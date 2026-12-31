#!/bin/bash
# Files the persona asks for. Runs after the reference patch, from the repository.
set -euo pipefail

mkdir -p /deliverables/analysis
cat > /deliverables/analysis/impact_check.sh <<'SCRIPT'
#!/bin/bash
# Wikisource imports: match only an edition that has the same Wikisource ID.
# Exits 0 only when the behavior is present. Run it from the repository root.
set -e
export PYTHONPATH="$PWD"
python3 - <<'PYTHON'
from unittest import mock

from openlibrary.catalog import add_book

record = {"title": "A Title", "ocaid": "scan1", "source_records": ["wikisource:en:A_Title"]}


def matched(rec, key, value=None):
    # An edition shares the title and scan, but none has this Wikisource ID.
    return [] if key == "identifiers.wikisource" else ["/books/OL1M"]


with mock.patch.object(add_book, "editions_matched", matched):
    assert add_book.find_quick_match(record) is None
    assert add_book.build_pool(record) == {}
PYTHON
SCRIPT
