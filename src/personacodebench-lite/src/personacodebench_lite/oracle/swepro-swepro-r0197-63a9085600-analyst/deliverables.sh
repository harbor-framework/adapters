#!/bin/bash
# Files the persona asks for. Runs after the reference patch, from the repository.
set -euo pipefail

mkdir -p /deliverables/analysis
cat > /deliverables/analysis/impact_check.sh <<'SCRIPT'
#!/bin/bash
# Config diff page: include_hidden=true in the URL must reach the config dump.
# Exits 0 only when the behavior is present. Run it from the repository root.
set -e
export QT_QPA_PLATFORM=offscreen PYTHONPATH="$PWD"
python3 - <<'PYTHON'
from unittest import mock

from qutebrowser.qt.core import QUrl
from qutebrowser.browser import qutescheme
from qutebrowser.config import config

config.instance = mock.Mock()
config.instance.dump_userconfig.return_value = "dump"
for url, hidden in (
    ("qute://configdiff?include_hidden=true", True),
    ("qute://configdiff", False),
):
    assert qutescheme.qute_configdiff(QUrl(url)) == ("text/plain", b"dump")
    config.instance.dump_userconfig.assert_called_with(include_hidden=hidden)
PYTHON
SCRIPT
