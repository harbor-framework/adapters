#!/bin/bash
# Files the persona asks for. Runs after the reference patch, from the repository.
set -euo pipefail

mkdir -p /deliverables/security
cat > /deliverables/security/REVIEW.txt <<'REVIEW'
doc/changelog.asciidoc - announces that dark mode can be changed at runtime
doc/help/settings.asciidoc - documents URL patterns and the older-version limit
qutebrowser/browser/webengine/darkmode.py - adds the Qt 6.7 variant without the startup switch
qutebrowser/browser/webengine/webenginesettings.py - maps the setting to the ForceDarkMode attribute
qutebrowser/config/configdata.yml - allows URL patterns and drops the restart requirement
REVIEW
