"""Install the public manual before Harbor's keepalive command starts."""

import os
import sys
from pathlib import Path

from bridge import request

if Path("/opt/fle-api/require_offline.py").is_file():
    from require_offline import require_offline

    require_offline()

manual = request("/manual", timeout=30)["manual"]
Path("/opt/fle-api/manual.md").write_text(manual)
command = sys.argv[1:] or ["sleep", "infinity"]
os.execvp(command[0], command)
