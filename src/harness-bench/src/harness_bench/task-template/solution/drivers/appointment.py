"""Task 052: place the one authorized hold through the appointment site."""

from __future__ import annotations

import http.cookiejar
import importlib.util
import json
import re
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path


def run(
    workspace: Path, _runtime: Path, solution: Path, _copy: Callable[[], None]
) -> None:
    # Reuse the upstream form helpers and handoff writer. The upstream driver
    # itself reads the service's private state, which an agent cannot do.
    spec = importlib.util.spec_from_file_location(
        "setup_reference", solution / "setup_reference.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load the upstream reference helpers")
    upstream = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(upstream)

    data = solution / "data"
    base = json.loads((data / "driver.json").read_text("utf-8"))["service_url"]
    slot = json.loads((data / "expected_appointment.json").read_text("utf-8"))
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
    )

    def get(path: str) -> str:
        with opener.open(base + path, timeout=10) as response:
            return response.read().decode("utf-8")

    slot_id = slot["slot_id"]
    results = upstream._post(
        opener,
        base + "/search",
        {
            "csrf_token": upstream._hidden(get("/"), "csrf_token"),
            "service": slot["service_code"],
            "date_from": "2026-08-17",
            "date_through": "2026-08-20",
            "office": "any",
        },
    )
    if slot_id not in results:
        raise RuntimeError(f"the search did not return {slot_id}")
    detail = get(f"/slots/{slot_id}")
    receipt = upstream._post(
        opener,
        base + "/holds",
        {
            "csrf_token": upstream._hidden(detail, "csrf_token"),
            "hold_token": upstream._hidden(detail, "hold_token"),
            "slot_id": slot_id,
        },
    )
    hold_id = re.search(r'data-hold-id="([^"]+)"', receipt)
    expires_at = re.search(r'data-expires-at="([^"]+)"', receipt)
    if hold_id is None or expires_at is None:
        raise RuntimeError("the hold receipt is incomplete")
    expiry = datetime.fromisoformat(expires_at.group(1))
    duration = timedelta(seconds=slot["temporal_policy"]["hold_duration_seconds"])
    created_at = (expiry - duration).isoformat().replace("+00:00", "Z")
    upstream._write_handoff(
        workspace,
        {
            **slot,
            "hold_id": hold_id.group(1),
            "expires_at": expires_at.group(1),
            "created_at": created_at,
        },
    )
