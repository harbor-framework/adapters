"""HTTP over the gameplay socket shared with the bridge."""

import json
import socket
from http.client import HTTPConnection

SOCKET = "/run/fle-game/bridge.sock"


def request(path, body=None, *, token=None, timeout=850):
    payload = None if body is None else json.dumps(body, allow_nan=False).encode()
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    connection = HTTPConnection("localhost", timeout=timeout)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(SOCKET)
        connection.sock = sock
        connection.request("GET" if body is None else "POST", path, payload, headers)
        with connection.getresponse() as response:
            value = json.load(response)
            if response.status != 200:
                raise RuntimeError(f"Bridge HTTP {response.status}: {value['error']}")
            return value
