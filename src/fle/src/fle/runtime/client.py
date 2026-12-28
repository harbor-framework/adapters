"""Persistent Python executor inside the unprivileged agent container."""

import argparse
import builtins
import contextlib
import fcntl
import http.client
import io
import json
import signal
import socket
import subprocess
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

from bridge import request
from fle.env.namespace import FactorioNamespace
from wire import decode, encode

SOCKET = "/tmp/fle-agent-python.sock"


def tool(name, namespace):
    def call(*args, **kwargs):
        result = request(
            "/tool", {"tool": name, "args": encode(args), "kwargs": encode(kwargs)}
        )
        if "error" in result:
            error_type = getattr(
                builtins, result.get("error_type", "RuntimeError"), RuntimeError
            )
            if not isinstance(error_type, type) or not issubclass(
                error_type, Exception
            ):
                error_type = RuntimeError
            raise error_type(result["error"])
        if "player_location" in result:
            namespace.player_location = decode(result["player_location"])
        return decode(result["value"])

    return call


def timed_out(signum, frame):
    raise TimeoutError("Program exceeded 120 seconds")


def partial_output(namespace, max_lines=64):
    """Mirror pinned FactorioInstance._extract_partial_output on failed eval."""
    lines = []
    for key, values in namespace.logging_results.items():
        if namespace.execution_trace:
            lines.extend(f"{line}: {value}" for line, value in values)
        else:
            lines.extend(f"{key}: {value}" for value in values)
    if len(lines) > max_lines:
        lines = [
            f"... {len(lines) - max_lines} lines truncated ...",
            *lines[-max_lines:],
        ]
    return "\n".join(lines)


class Executor(BaseHTTPRequestHandler):
    namespace: FactorioNamespace

    def log_message(self, format, *args):
        pass

    def do_POST(self):
        output = io.StringIO()
        status = 200
        try:
            size = int(self.headers["Content-Length"])
            if not 0 <= size <= 1024 * 1024:
                raise ValueError("Program exceeds 1 MiB")
            code = self.rfile.read(size).decode()
            if self.path == "/observe":
                result = request(
                    "/observe",
                    {"functions": [str(fn) for fn in self.namespace.get_functions()]},
                )
                self.namespace.player_location = decode(result.pop("player_location"))
                self.respond(200, result)
                return
            step = request("/begin", {})["step"]
            started = time.monotonic()
            self.namespace.logging_results = {}
            try:
                signal.alarm(120)
                with (
                    contextlib.redirect_stdout(output),
                    contextlib.redirect_stderr(output),
                ):
                    _, _, program_output = self.namespace.eval_with_timeout(code)
            except BaseException:  # noqa: BLE001
                signal.alarm(0)
                traceback.print_exc(file=output)
                # FLE routes print and caught timeouts into the namespace log.
                # A rejected post-deadline score RPC can bypass its formatter.
                program_output = "\n".join(
                    filter(None, (partial_output(self.namespace), output.getvalue()))
                )
            finally:
                signal.alarm(0)
            result = request(
                "/finish",
                {
                    "step": step,
                    "code": code,
                    "output": program_output,
                    "elapsed": min(time.monotonic() - started, 130),
                },
            )
        except Exception as error:  # noqa: BLE001
            status = 503
            result = {"error": str(error), "output": output.getvalue()}
        self.respond(status, result)

    def respond(self, status, result):
        payload = json.dumps(result).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class UnixServer(HTTPServer):
    address_family = socket.AF_UNIX

    def get_request(self):
        connection, _ = super().get_request()
        return connection, ("localhost", 0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("program", nargs="?", type=Path)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--request", type=Path)
    args = parser.parse_args()
    if args.serve:
        signal.signal(signal.SIGALRM, timed_out)
        tools = request("/manual")["tools"]
        namespace = FactorioNamespace(SimpleNamespace(tcp_port=27015), 0)
        for name in tools:
            setattr(namespace, name, tool(name, namespace))
        namespace._freeze_protected_names()
        Executor.namespace = namespace
        UnixServer(SOCKET, Executor).serve_forever()
        return
    operation = None
    if args.request:
        operation = json.loads(args.request.read_text())
        if operation["path"] not in ("/execute", "/observe"):
            print(json.dumps(request(operation["path"], operation.get("body", {}))))
            return
    if args.program is None and operation is None:
        parser.error("a program path is required")
    # Serialize submissions including daemon startup. No second program can begin
    # until its predecessor's holdout and complete output have returned.
    with Path(SOCKET + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        submit(args, operation)


def connect_executor():
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(900)
        sock.connect(SOCKET)
        return sock
    except OSError:
        sock.close()
        raise


def ensure_executor():
    # Called under the submission lock. Only retry connection establishment,
    # never resend a program whose execution may have started.
    restarted = False
    try:
        return connect_executor(), restarted
    except FileNotFoundError:
        pass
    except ConnectionRefusedError:
        if not Path(SOCKET).is_socket():
            raise
        Path(SOCKET).unlink()
        restarted = True

    with Path("/workspace/fle-executor.log").open("a") as log:
        process = subprocess.Popen(
            [sys.executable, __file__, "--serve"],
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError(
                "FLE executor startup failed; see /workspace/fle-executor.log"
            )
        try:
            return connect_executor(), restarted
        except (FileNotFoundError, ConnectionRefusedError):
            time.sleep(0.1)
    raise TimeoutError(
        "FLE executor was not ready after 10 seconds; see /workspace/fle-executor.log"
    )


def submit(args, operation):
    path = operation["path"] if operation else "/execute"
    code = (
        operation.get("code", "{}").encode() if operation else args.program.read_bytes()
    )
    connection = http.client.HTTPConnection("localhost", timeout=900)
    connection.sock, restarted = ensure_executor()
    try:
        connection.request("POST", path, code)
        response = connection.getresponse()
        result = json.loads(response.read())
    finally:
        connection.close()
    if restarted:
        result["executor_restarted"] = True
        result["warning"] = "Executor restarted. Python state was lost."
    with Path("/workspace/fle-events.jsonl").open("a") as events:
        events.write(
            json.dumps({"path": path, "code": code.decode(), "response": result}) + "\n"
        )
    print(json.dumps(result))
    if response.status != 200:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
