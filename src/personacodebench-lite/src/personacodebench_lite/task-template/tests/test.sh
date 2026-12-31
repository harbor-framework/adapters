#!/bin/bash
set -uo pipefail

# Drop any reward the agent may have written. grade.py writes a reward only for
# a valid evaluation; if the judge or the test runner breaks, the file stays
# missing and Harbor records a verifier failure instead of a score of 0.
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json

if [ -x /opt/pcb-verifier/venv/bin/python ]; then
  # A separate verifier image brings its own Python.
  /opt/pcb-verifier/venv/bin/python /tests/grade.py
  exit
elif [ ! -d /tests/runtime ]; then
  python3 /tests/grade.py
  exit
fi

# This grader calls a judge and needs Python 3.12. The image's own python3 runs the official tests,
# so keep the original PATH and install the grader's interpreter elsewhere.
export PCB_IMAGE_PATH="$PATH"
PCB_HOME=/opt/pcb-verifier
# Some images do not run as root.
mkdir -p "$PCB_HOME" 2>/dev/null || PCB_HOME="$HOME/.pcb-verifier"
export UV_INSTALL_DIR="$PCB_HOME/bin"
export UV_CACHE_DIR="$PCB_HOME/cache"
export UV_PYTHON_INSTALL_DIR="$PCB_HOME/python"
export UV_NO_MODIFY_PATH=1
export UV_VERSION=0.9.22

installer="https://astral.sh/uv/$UV_VERSION/install.sh"
if grep -qs "github.com" /etc/hosts; then
  : # The image blocks GitHub, where the installer downloads from.
elif command -v curl >/dev/null 2>&1; then
  curl -LsSf --retry 3 "$installer" | sh || exit 1
elif command -v wget >/dev/null 2>&1; then
  wget -qO- "$installer" | sh || exit 1
fi
if [ ! -x "$UV_INSTALL_DIR/uv" ]; then
  # Name the index, because some images point pip at a server that is not running.
  python3 -m pip install --quiet --disable-pip-version-check \
    --index-url https://pypi.org/simple \
    --target "$PCB_HOME/pip" "uv==$UV_VERSION" || exit 1
  UV_INSTALL_DIR="$PCB_HOME/pip/bin"
fi

"$UV_INSTALL_DIR/uv" run --no-project --python 3.12 \
  --with "openai==2.24.0" --with "jsonschema==4.23.0" \
  python -I /tests/grade.py
