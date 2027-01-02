"""Sample frames exactly as ``read_video`` in MMVU's ``utils/video_process.py``.

Upstream decodes the whole video, encodes every frame as JPEG, and then keeps
``np.linspace(0, decoded - 1, total, dtype=int)``. This version decodes twice
and encodes only the selected frames, which gives the same bytes with far less
memory. A video with fewer frames than requested repeats frames, as upstream.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np


class FrameError(RuntimeError):
    """The video cannot be decoded."""


def _open(video: Path) -> cv2.VideoCapture:
    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise FrameError(f"could not open {video.name}")
    return capture


def count_frames(video: Path) -> int:
    """Count decodable frames; container metadata is often wrong."""
    capture = _open(video)
    try:
        count = 0
        while capture.read()[0]:
            count += 1
        return count
    finally:
        capture.release()


def select_indices(decoded: int, total: int) -> list[int]:
    if total < 1:
        raise ValueError("at least one frame is required")
    if decoded < 1:
        raise FrameError("the video has no decodable frame")
    if total == 1:
        return [0]
    return [int(i) for i in np.linspace(0, decoded - 1, total, dtype=int)]


def sample_frames(video: Path, total: int) -> tuple[int, list[int], list[bytes]]:
    """Return the decoded frame count, the selected indices, and JPEG bytes."""
    decoded = count_frames(video)
    indices = select_indices(decoded, total)
    wanted = set(indices)
    encoded: dict[int, bytes] = {}
    capture = _open(video)
    try:
        for index in range(decoded):
            success, frame = capture.read()
            if not success:
                raise FrameError(f"frame {index} was decodable only once")
            if index in wanted:
                success, buffer = cv2.imencode(".jpg", frame)
                if not success:
                    raise FrameError(f"frame {index} could not be encoded")
                encoded[index] = buffer.tobytes()
    finally:
        capture.release()
    return decoded, indices, [encoded[index] for index in indices]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--frames", type=int, required=True)
    args = parser.parse_args()
    decoded, indices, frames = sample_frames(args.video, args.frames)
    args.output.mkdir(parents=True)
    width = len(str(args.frames - 1))
    for position, data in enumerate(frames):
        (args.output / f"frame_{position:0{width}d}.jpg").write_bytes(data)
    digests = [hashlib.sha256(data).hexdigest() for data in frames]
    print(json.dumps({"decoded": decoded, "indices": indices, "sha256": digests}))


if __name__ == "__main__":
    main()
