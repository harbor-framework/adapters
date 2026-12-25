from __future__ import annotations

import base64
import hashlib
import http.server
import threading
from collections.abc import Iterator
from pathlib import Path

import cv2
import numpy as np
import pytest
from conftest import write_video

from mmvu.runtime import fetch_video
from mmvu.runtime.extract_frames import (
    FrameError,
    sample_frames,
    select_indices,
)


def encode_all_then_select(video: Path, total: int) -> list[bytes]:
    """The upstream algorithm, written out independently for synthetic videos."""
    capture = cv2.VideoCapture(str(video))
    encoded = []
    while True:
        success, frame = capture.read()
        if not success:
            break
        encoded.append(base64.b64encode(cv2.imencode(".jpg", frame)[1]).decode())
    capture.release()
    chosen = np.linspace(0, len(encoded) - 1, total, dtype=int)
    return [base64.b64decode(encoded[index]) for index in chosen]


@pytest.mark.parametrize("frames", [1, 5, 31, 32, 33, 100])
def test_sampling_matches_the_upstream_algorithm(tmp_path: Path, frames: int):
    video = write_video(tmp_path / "video.mp4", frames)
    decoded, indices, data = sample_frames(video, 32)
    assert decoded == frames
    assert len(data) == 32
    assert indices[0] == 0 and indices[-1] == frames - 1
    assert indices == sorted(indices)
    assert data == encode_all_then_select(video, 32)


def test_short_video_repeats_frames(tmp_path: Path):
    _, indices, data = sample_frames(write_video(tmp_path / "video.mp4", 3), 8)
    assert indices == [0, 0, 0, 0, 1, 1, 1, 2]
    assert len(set(data)) == 3


def test_single_frame_is_the_first():
    assert select_indices(100, 1) == [0]


def test_undecodable_video_is_an_error(tmp_path: Path):
    path = tmp_path / "video.mp4"
    path.write_bytes(b"not a video" * 100)
    with pytest.raises(FrameError):
        sample_frames(path, 32)
    with pytest.raises(FrameError):
        select_indices(0, 32)
    with pytest.raises(ValueError):
        select_indices(10, 0)


PAYLOAD = b"synthetic video bytes" * 1000
SHA256 = hashlib.sha256(PAYLOAD).hexdigest()


@pytest.fixture
def server() -> Iterator[tuple[str, list[str]]]:
    """Serve scripted replies: full, cut short, corrupt, or an HTTP error."""
    script: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            step = script.pop(0) if script else "full"
            if step == "error":
                self.send_error(503)
                return
            body = PAYLOAD if step != "corrupt" else b"x" * len(PAYLOAD)
            self.send_response(200)
            if step == "chunked":
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                self.wfile.write(b"1000\r\n" + body[:100])
                return
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body[:500] if step == "truncated" else body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{httpd.server_port}/video.mp4", script
        httpd.shutdown()


def fetch(url: str, target: Path) -> Path:
    return fetch_video.fetch(url, SHA256, len(PAYLOAD), target, backoff=0)


@pytest.mark.parametrize("failures", [["error", "truncated", "corrupt"], ["chunked"]])
def test_fetch_retries_until_the_checksum_matches(
    server, tmp_path: Path, failures: list[str]
):
    url, script = server
    script[:] = [*failures, "full"]
    target = fetch(url, tmp_path / "cache/video.mp4")
    assert target.read_bytes() == PAYLOAD
    assert [path.name for path in target.parent.iterdir()] == ["video.mp4"]


def test_fetch_gives_up_without_leaving_a_file(server, tmp_path: Path):
    url, script = server
    script[:] = ["corrupt"] * fetch_video.ATTEMPTS
    with pytest.raises(fetch_video.VideoError, match="checksum mismatch"):
        fetch(url, tmp_path / "cache/video.mp4")
    assert list((tmp_path / "cache").iterdir()) == []


def test_interrupted_cache_entry_is_replaced(server, tmp_path: Path):
    """Upstream would accept this truncated file on every later run."""
    url, script = server
    target = tmp_path / "video.mp4"
    target.write_bytes(PAYLOAD[:100])
    assert fetch(url, target).read_bytes() == PAYLOAD
    script[:] = ["error"] * 10
    assert fetch(url, target).read_bytes() == PAYLOAD  # cached, no request
    assert len(script) == 10
