"""HTTP transport for the private FLE backend."""

import hmac
import json
import logging
import os
import secrets
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import UnixStreamServer

from backend import Backend, InfrastructureError, InvalidAction
from bridge import SOCKET

logger = logging.getLogger(__name__)
MAX_BODY = 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    backend: Backend
    token: str

    def log_message(self, format, *args):
        logger.debug(format, *args)

    def respond(self, status, value):
        payload = json.dumps(value, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        try:
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            # A client alarm can close /tool before the bridge finishes the
            # request. Keep the episode healthy for its subsequent /finish.
            logger.debug("Client disconnected during %s", self.path)

    def do_GET(self):
        if self.path == "/health":
            self.respond(200, {"ready": True})
        elif self.path == "/manual":
            self.respond(
                200,
                {"manual": self.backend.manual, "tools": sorted(self.backend.tools)},
            )
        else:
            self.respond(404, {"error": "Unknown endpoint"})

    def do_POST(self):
        try:
            if self.path == "/result":
                if not hmac.compare_digest(
                    self.headers.get("Authorization", ""), f"Bearer {self.token}"
                ):
                    self.respond(401, {"error": "Unauthorized"})
                    return
                self.respond(200, self.backend.finalize())
                return
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                raise InvalidAction("Request body must be between 1 byte and 1 MiB")
            self.connection.settimeout(10)
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise InvalidAction("Expected a JSON object")
            if self.path == "/begin":
                result = self.backend.begin()
            elif self.path == "/tool":
                result = self.backend.call(body)
            elif self.path == "/finish":
                if not isinstance(body.get("code"), str) or not isinstance(
                    body.get("output"), str
                ):
                    raise InvalidAction("Expected program code and output strings")
                if (
                    type(body.get("elapsed")) not in (float, int)
                    or not 0 <= body["elapsed"] <= 130
                ):
                    raise InvalidAction("Invalid execution duration")
                result = self.backend.finish(body)
            elif self.path == "/session":
                result = self.backend.session()
            elif self.path == "/observe":
                result = self.backend.observe(body.get("functions"))
            elif self.path == "/parse":
                result = self.backend.parse(body.get("text"))
            elif self.path == "/feedback":
                result = self.backend.feedback(body.get("step"))
            elif self.path == "/step-prompt":
                result = {"text": self.backend.prompts.render("step_content", **body)}
            else:
                self.respond(404, {"error": "Unknown endpoint"})
                return
            self.respond(200, result)
        except (InvalidAction, ValueError, KeyError, TypeError) as error:
            self.respond(400, {"error": str(error)})
        except InfrastructureError as error:
            logger.exception("FLE infrastructure failure")
            self.respond(503, {"error": str(error)})
        except Exception:
            logger.exception("Unexpected bridge failure")
            self.backend.failure = "Internal bridge failure"
            self.respond(503, {"error": "Internal bridge failure"})


class EpisodeServer(UnixStreamServer):
    def get_request(self):
        connection, _ = super().get_request()
        return connection, ("localhost", 0)

    def service_actions(self):
        try:
            Handler.backend.expire_step()
        except InfrastructureError:
            logger.exception("Failed to finalize expired program step")


def main():
    os.umask(0o077)
    secret = Path("/run/fle-verifier/token")
    secret.parent.mkdir(parents=True, exist_ok=True)
    Handler.token = secrets.token_hex(32)
    secret.write_text(Handler.token)
    secret.chmod(0o600)
    path = Path(SOCKET)
    path.unlink(missing_ok=True)
    Handler.backend = Backend()
    with EpisodeServer(SOCKET, Handler) as server:
        # The agent gets a read-only mount and may connect but cannot replace it.
        path.chmod(0o666)
        server.serve_forever()


if __name__ == "__main__":
    main()
