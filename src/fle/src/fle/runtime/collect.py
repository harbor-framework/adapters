"""Finalize the episode inside the bridge after Harbor stops the agent."""

import json
from pathlib import Path

from bridge import request


def main():
    token = Path("/run/fle-verifier/token").read_text().strip()
    result = request("/result", {}, token=token)
    Path("/opt/bridge/result.json").write_text(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
