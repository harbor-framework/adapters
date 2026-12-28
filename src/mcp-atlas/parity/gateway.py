"""Shared model gateway for the MCP Atlas parity experiment.

Both sides send every agent and judge request through this gateway, so they use the
same model settings:

* ``/upstream/...`` and ``/harbor/...`` forward agent requests unchanged, except that
  reasoning ("thinking") is disabled.
* ``/judge/...`` adapts the upstream scorer's ``json_schema`` request to DeepSeek's
  ``json_object`` mode and validates the reply against the upstream claim schema.

Each response's ``model`` and ``system_fingerprint`` are appended to the usage log, which
records which model actually served the run.

Environment: PARITY_PROVIDER_URL (chat completions URL), PARITY_PROVIDER_KEY,
PARITY_GATEWAY_TOKEN (bearer token clients must send), PARITY_USAGE_LOG,
PARITY_GATEWAY_HOST, PARITY_GATEWAY_PORT (default 18114), PARITY_MODEL (default deepseek-flash).
"""

import hmac
import json
import os
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from jsonschema import validate
from jsonschema.exceptions import ValidationError

MODEL = os.environ.get("PARITY_MODEL", "deepseek-flash")
ROLES = {"upstream", "harbor", "judge"}
PROVIDER_URL = os.environ["PARITY_PROVIDER_URL"]
PROVIDER_KEY = os.environ["PARITY_PROVIDER_KEY"]
LOCAL_TOKEN = os.environ["PARITY_GATEWAY_TOKEN"]
USAGE_LOG = Path(os.environ["PARITY_USAGE_LOG"])
LOCK = threading.Lock()


class Gateway(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if self.path == "/health":
            self.send_response(200)
            self.end_headers()
        else:
            self.send_error(404)

    def do_POST(self):
        segments = self.path.strip("/").split("/")
        if len(segments) != 4 or segments[0] not in ROLES or segments[1:] != [
            "v1", "chat", "completions",
        ]:
            self.send_error(404)
            return
        if not hmac.compare_digest(self.headers.get("Authorization", ""), f"Bearer {LOCAL_TOKEN}"):
            self.send_error(401)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 50_000_000:
                self.send_error(413)
                return
            payload = json.loads(self.rfile.read(size))
            if payload.get("model") != MODEL or payload.get("stream"):
                self.send_error(400, "Unexpected model or response mode")
                return
            if segments[0] == "judge":
                schema = payload["response_format"]["json_schema"]["schema"]
                payload["messages"][-1]["content"] += (
                    "\nReturn a single JSON object matching this JSON schema:\n" + json.dumps(schema)
                )
                payload["response_format"] = {"type": "json_object"}
                payload["max_tokens"] = 2048
            else:
                schema = None
            payload["thinking"] = {"type": "disabled"}
            request = Request(PROVIDER_URL, json.dumps(payload).encode(), {
                "Authorization": f"Bearer {PROVIDER_KEY}", "Content-Type": "application/json",
            })
            with urlopen(request, timeout=75) as response:
                result = json.load(response)
        except HTTPError as exc:
            self.send_error(exc.code, f"Provider returned HTTP {exc.code}")
            return
        except (URLError, TimeoutError):
            self.send_error(502, "Provider request failed")
            return
        except (ValueError, KeyError, TypeError):
            self.send_error(400, "Invalid request format")
            return
        with LOCK, USAGE_LOG.open("a") as output:
            output.write(json.dumps({
                "side": segments[0], "time": datetime.now(timezone.utc).isoformat(),
                "model": result.get("model"), "system_fingerprint": result.get("system_fingerprint"),
                "usage": result.get("usage") or {},
            }) + "\n")
        if schema is not None:
            try:
                validate(json.loads(result["choices"][0]["message"]["content"]), schema)
            except (ValidationError, ValueError, KeyError, IndexError, TypeError):
                self.send_error(422, "Judge response failed the upstream claim schema")
                return
        content = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


if __name__ == "__main__":
    host = os.environ["PARITY_GATEWAY_HOST"]
    port = int(os.environ.get("PARITY_GATEWAY_PORT", "18114"))
    ThreadingHTTPServer((host, port), Gateway).serve_forever()
