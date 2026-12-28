"""Connect OpenRCA's controller to a worker inside the Harbor container.

The worker has a per-cell deadline, but does not provide upstream's separate
Docker network, filesystem, or memory isolation.
"""

from __future__ import annotations

import json
import os
import selectors
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_CODE_BYTES = 64 * 1024
MAX_REPLY_BYTES = 1024 * 1024
_client: Any = None


def set_client(client: Any) -> None:
    global _client
    _client = client


def get_chat_completion(messages: list[dict[str, str]]) -> str | None:
    if _client is None:
        raise RuntimeError("No OpenRCA model client is configured")
    return _client.complete(messages)


class SandboxTerminatedError(Exception):
    pass


@dataclass(frozen=True)
class ExecutionResult:
    success: bool
    result: str = ""
    error: str = ""


class SandboxedKernel:
    """Stateful upstream worker, supervised within the task container."""

    def __init__(self, timeout: float = 60) -> None:
        self.timeout = timeout
        self.closed = False
        self._buffer = bytearray()
        self._process = subprocess.Popen(
            [sys.executable, "-u", str(Path(__file__).with_name("worker.py"))],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            start_new_session=True,
            env={
                "PATH": os.environ.get("PATH", ""),
                "HOME": "/tmp",
                "IPYTHONDIR": "/tmp/ipython",
                "MPLCONFIGDIR": "/tmp/matplotlib",
                "OPENBLAS_NUM_THREADS": "1",
                "OMP_NUM_THREADS": "1",
            },
        )
        try:
            os.set_blocking(self._process.stdin.fileno(), False)
            os.set_blocking(self._process.stdout.fileno(), False)
            if self._read_reply(time.monotonic() + 30) != {"ready": True}:
                raise RuntimeError("Invalid worker startup response")
        except BaseException:
            self.close()
            raise

    def _read_reply(self, deadline: float) -> Any:
        with selectors.DefaultSelector() as selector:
            selector.register(self._process.stdout, selectors.EVENT_READ)
            while b"\n" not in self._buffer:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise RuntimeError("Sandbox execution timed out")
                chunk = os.read(self._process.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError("Sandbox exited without a response")
                self._buffer.extend(chunk)
                if len(self._buffer) > MAX_REPLY_BYTES:
                    raise RuntimeError("Sandbox output limit exceeded")
        line, _, rest = self._buffer.partition(b"\n")
        self._buffer = bytearray(rest)
        return json.loads(line)

    def _write_request(self, payload: bytes, deadline: float) -> None:
        with selectors.DefaultSelector() as selector:
            selector.register(self._process.stdin, selectors.EVENT_WRITE)
            pending = memoryview(payload)
            while pending:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise RuntimeError("Sandbox execution timed out")
                pending = pending[os.write(self._process.stdin.fileno(), pending) :]

    def run_cell(self, code: str) -> ExecutionResult:
        if self.closed:
            raise SandboxTerminatedError("Sandbox is closed")
        if not isinstance(code, str) or len(code.encode("utf-8")) > MAX_CODE_BYTES:
            return ExecutionResult(False, error="Invalid or oversized Python cell")
        deadline = time.monotonic() + self.timeout
        try:
            self._write_request((json.dumps({"code": code}) + "\n").encode(), deadline)
            reply = self._read_reply(deadline)
            if (
                not isinstance(reply, dict)
                or set(reply) != {"success", "result", "error"}
                or type(reply["success"]) is not bool
                or not isinstance(reply["result"], str)
                or not isinstance(reply["error"], str)
            ):
                raise RuntimeError("Invalid sandbox execution response")
            return ExecutionResult(**reply)
        except TimeoutError:
            self.close()
            raise
        except Exception as error:
            self.close()
            raise SandboxTerminatedError(
                f"Sandbox execution terminated: {error}"
            ) from error
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            os.killpg(self._process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self._process.wait()
        self._process.stdin.close()
        self._process.stdout.close()
