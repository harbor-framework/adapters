#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy==2.3.1"]
# ///
"""Write a DIAGNOSTIC SMOKE SUBMISSION for one 4DCodeBench case: a placeholder world.

    uv run scripts/real_pilot/smoke_world.py --like <reference.mp4> --out <dir>
    uv run scripts/real_pilot/smoke_world.py --frames 84 --width 1280 --height 720 --fps 30/1 --out <dir>

This is NOT a reconstruction of the case's video and NOT an oracle. It is a fixed,
deliberately simple scene used to exercise the scoring paths (the original
4DCodeBench scorer and the Harbor verifier) on a released case, so that both can be
compared on the same submitted bytes. Its metric values say nothing about any agent.

It reads only what an agent may read: the video's frame count, size and frame rate
(`--like` runs ffprobe on it). No pixel of the video, no annotation and no estimate
is used. The scene, in the upstream world format (harness/agent_context/world-format.md):

    camera.json        a fixed pinhole camera, principal point (W/2, H/2), at (0, 0, 1.2) m
                       looking along +Y (world Z-up)
    meshes/1.npz       a static wall: a closed box 4 m in front of the camera that fills the view
    meshes/2.npz       a 0.5 m cube moving across the view, the same vertices as its dynamics
    dynamics/cube.npz  pos (F, 8, 3) float32, ids [2] uint16, faces (12, 3) int32
    render.mp4         the two meshes rasterised through camera.json (flat-shaded z-buffer),
                       H.264 at exactly F frames, W x H and the given frame rate

and `solution/build.sh` with a copy of this script, which rebuild the same world
without reading the video, as TASK.md asks of a solution.

Requires numpy and ffmpeg/ffprobe on PATH.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np

LABEL = "4DCodeBench DIAGNOSTIC SMOKE SUBMISSION (placeholder scene; not a reconstruction, not an oracle)"
CAMERA_HEIGHT = 1.2      # m
WALL_DISTANCE = 4.0      # m, camera to the wall's front face
WALL_DEPTH = 0.2         # m, thickness of the wall box
CUBE_SIDE = 0.5          # m
CUBE_DISTANCE = 2.5      # m
MARGIN = 1.5             # the wall extends this factor beyond the view on every side

# a cube's 12 triangles, outward-facing (counter-clockwise seen from outside)
BOX_FACES = np.array([
    [0, 2, 1], [0, 3, 2],      # -z
    [4, 5, 6], [4, 6, 7],      # +z
    [0, 1, 5], [0, 5, 4],      # -y
    [2, 3, 7], [2, 7, 6],      # +y
    [1, 2, 6], [1, 6, 5],      # +x
    [0, 4, 7], [0, 7, 3],      # -x
], dtype=np.int32)


def box(low, high) -> np.ndarray:
    """The 8 corners of an axis-aligned box, in BOX_FACES order."""
    (x0, y0, z0), (x1, y1, z1) = low, high
    return np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                     [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], dtype=np.float32)


def camera(width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
    focal = float(max(width, height))
    intrinsics = np.array([[focal, 0.0, width / 2], [0.0, focal, height / 2], [0.0, 0.0, 1.0]])
    # camera axes: +x right, +y down, +z forward = world +X, -Z, +Y
    rotation = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]])
    extrinsic = np.eye(4)
    extrinsic[:3, :3] = rotation
    extrinsic[:3, 3] = [0.0, 0.0, CAMERA_HEIGHT]
    return intrinsics, extrinsic


def scene(frames: int, width: int, height: int) -> dict:
    intrinsics, extrinsic = camera(width, height)
    focal = intrinsics[0, 0]
    half_w = MARGIN * WALL_DISTANCE * (width / 2) / focal
    half_h = MARGIN * WALL_DISTANCE * (height / 2) / focal
    wall = box((-half_w, WALL_DISTANCE, CAMERA_HEIGHT - half_h),
               (half_w, WALL_DISTANCE + WALL_DEPTH, CAMERA_HEIGHT + half_h))
    # the cube crosses 60% of the view width at its distance, with a small vertical bob
    reach = 0.6 * CUBE_DISTANCE * (width / 2) / focal - CUBE_SIDE / 2
    t = np.linspace(0.0, 1.0, frames) if frames > 1 else np.zeros(1)
    centres = np.stack([-reach + 2 * reach * t, np.full(frames, CUBE_DISTANCE),
                        CAMERA_HEIGHT + 0.15 * np.sin(2 * np.pi * t)], axis=1)
    unit = box((-0.5, -0.5, -0.5), (0.5, 0.5, 0.5)) * CUBE_SIDE
    cube = (centres[:, None, :] + unit[None]).astype(np.float32)          # (F, 8, 3)
    return {"intrinsics": intrinsics, "extrinsic": extrinsic, "wall": wall, "cube": cube}


def project(points: np.ndarray, intrinsics: np.ndarray, extrinsic: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Pixel coordinates (u, v) and camera depth z of world points."""
    rotation, origin = extrinsic[:3, :3], extrinsic[:3, 3]
    local = (points - origin) @ rotation          # R^T (p - t), row-vector form
    z = local[:, 2]
    uv = (local[:, :2] / z[:, None]) * intrinsics[[0, 1], [0, 1]] + intrinsics[:2, 2]
    return uv, z


def rasterise(image, depth, vertices, faces, colors, intrinsics, extrinsic) -> None:
    """Draw triangles into `image`/`depth` with a z-buffer; pixel (i, j) is sampled at its centre."""
    height, width = depth.shape
    uv, z = project(vertices.astype(np.float64), intrinsics, extrinsic)
    for face, color in zip(faces, colors):
        p, w = uv[face], z[face]
        if (w <= 1e-6).any():
            continue
        x0, x1 = int(max(0, np.floor(p[:, 0].min()))), int(min(width, np.ceil(p[:, 0].max()) + 1))
        y0, y1 = int(max(0, np.floor(p[:, 1].min()))), int(min(height, np.ceil(p[:, 1].max()) + 1))
        if x0 >= x1 or y0 >= y1:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        (ax, ay), (bx, by), (cx, cy) = p
        area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        if abs(area) < 1e-12:
            continue
        l0 = ((bx - xs) * (cy - ys) - (by - ys) * (cx - xs)) / area
        l1 = ((cx - xs) * (ay - ys) - (cy - ys) * (ax - xs)) / area
        l2 = 1.0 - l0 - l1
        inside = (l0 >= 0) & (l1 >= 0) & (l2 >= 0)
        if not inside.any():
            continue
        inverse = l0 / w[0] + l1 / w[1] + l2 / w[2]           # perspective-correct 1/z
        zz = np.where(inside, 1.0 / np.maximum(inverse, 1e-12), np.inf)
        window = depth[y0:y1, x0:x1]
        nearer = zz < window
        window[nearer] = zz[nearer]
        image[y0:y1, x0:x1][nearer] = color


def face_colors(vertices: np.ndarray, base) -> np.ndarray:
    """Flat Lambert shading of BOX_FACES under a fixed light, as uint8 RGB."""
    tri = vertices[BOX_FACES].astype(np.float64)
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normals /= np.linalg.norm(normals, axis=1, keepdims=True)
    light = np.array([0.4, -0.8, 0.45])            # towards the light: camera side, above
    light /= np.linalg.norm(light)
    shade = 0.35 + 0.65 * np.clip(normals @ light, 0, 1)
    return (np.asarray(base, dtype=np.float64)[None] * shade[:, None]).clip(0, 255).astype(np.uint8)


def wall_texture(width, height, intrinsics, extrinsic) -> np.ndarray:
    """A world-space 0.5 m checker on the wall's front face, as seen from the camera."""
    xs, ys = np.meshgrid(np.arange(width) + 0.5, np.arange(height) + 0.5)
    rays = np.stack([(xs - intrinsics[0, 2]) / intrinsics[0, 0], (ys - intrinsics[1, 2]) / intrinsics[1, 1],
                     np.ones_like(xs)], axis=-1) @ extrinsic[:3, :3].T
    t = (WALL_DISTANCE - extrinsic[1, 3]) / rays[..., 1]
    hit = extrinsic[:3, 3] + rays * t[..., None]
    checker = (np.floor(hit[..., 0] / 0.5) + np.floor(hit[..., 2] / 0.5)) % 2
    return np.where(checker[..., None] == 1, [196, 190, 176], [120, 128, 140]).astype(np.uint8)


def even(n: int) -> bool:
    return n % 2 == 0


def write_world(world: Path, frames: int, width: int, height: int, fps: str) -> None:
    rate = Fraction(fps)
    if frames < 1 or width < 2 or height < 2 or rate <= 0:
        raise SystemExit(f"invalid video shape: {frames} frames, {width}x{height}, {fps} fps")
    data = scene(frames, width, height)
    if world.exists():
        shutil.rmtree(world)
    (world / "meshes").mkdir(parents=True)
    (world / "dynamics").mkdir()
    (world / "camera.json").write_text(json.dumps({
        "intrinsics": data["intrinsics"].tolist(), "extrinsic": data["extrinsic"].tolist()}, indent=2) + "\n",
        encoding="utf-8", newline="\n")
    digits = 4
    np.savez_compressed(world / "meshes/1.npz", **{
        f"{kind}_{t:0{digits}d}": (data["wall"] if kind == "vertices" else BOX_FACES)
        for t in range(frames) for kind in ("vertices", "faces")})
    np.savez_compressed(world / "meshes/2.npz", **{
        f"{kind}_{t:0{digits}d}": (data["cube"][t] if kind == "vertices" else BOX_FACES)
        for t in range(frames) for kind in ("vertices", "faces")})
    np.savez_compressed(world / "dynamics/cube.npz", pos=data["cube"], ids=np.array([2], dtype=np.uint16),
                        faces=BOX_FACES)

    background = wall_texture(width, height, data["intrinsics"], data["extrinsic"])
    wall_depth = np.full((height, width), np.inf)
    scratch = background.copy()
    rasterise(scratch, wall_depth, data["wall"], BOX_FACES, np.zeros((12, 3), np.uint8),
              data["intrinsics"], data["extrinsic"])
    sky = ~np.isfinite(wall_depth)
    background[sky] = (70, 90, 120)
    pix_fmt = "yuv420p" if even(width) and even(height) else "yuv444p"
    command = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{width}x{height}", "-framerate", f"{rate.numerator}/{rate.denominator}", "-i", "-",
               "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", pix_fmt,
               "-movflags", "+faststart", str(world / "render.mp4")]
    encoder = subprocess.Popen(command, stdin=subprocess.PIPE)
    try:
        for t in range(frames):
            image, depth = background.copy(), wall_depth.copy()
            rasterise(image, depth, data["cube"][t], BOX_FACES, face_colors(data["cube"][t], (205, 60, 45)),
                      data["intrinsics"], data["extrinsic"])
            encoder.stdin.write(np.ascontiguousarray(image).tobytes())
    finally:
        encoder.stdin.close()
    if encoder.wait() != 0:
        raise SystemExit("ffmpeg failed to encode render.mp4")


def probe(video: Path) -> tuple[int, int, int, str]:
    """(frames, width, height, r_frame_rate) by decoding every frame, as the scorer counts them."""
    result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                             "-show_entries", "stream=nb_read_frames,width,height,r_frame_rate",
                             "-of", "json", str(video)], capture_output=True, text=True, check=True)
    stream = json.loads(result.stdout)["streams"][0]
    return int(stream["nb_read_frames"]), int(stream["width"]), int(stream["height"]), stream["r_frame_rate"]


BUILD_SH = """#!/usr/bin/env bash
# {label}
#
# Rebuilds the placeholder world of this diagnostic submission from fixed parameters
# ({frames} frames, {width}x{height}, {fps} fps). It does not read the input video and
# is not a reconstruction of it; it exists to exercise the scorer on a released case.
set -euo pipefail
here="$(cd "$(dirname "${{BASH_SOURCE[0]}}")" && pwd)"
python3 "$here/smoke_world.py" --frames {frames} --width {width} --height {height} --fps {fps} \\
    --world /workspace/world
"""


def write_solution(solution: Path, frames: int, width: int, height: int, fps: str) -> None:
    if solution.exists():
        shutil.rmtree(solution)
    solution.mkdir(parents=True)
    shutil.copyfile(Path(__file__).resolve(), solution / "smoke_world.py")
    build = solution / "build.sh"
    build.write_text(BUILD_SH.format(label=LABEL, frames=frames, width=width, height=height, fps=fps),
                     encoding="utf-8", newline="\n")
    build.chmod(0o755)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--like", type=Path, help="read frames, size and frame rate from this video (ffprobe)")
    parser.add_argument("--frames", type=int)
    parser.add_argument("--width", type=int)
    parser.add_argument("--height", type=int)
    parser.add_argument("--fps", help="frame rate as ffprobe's r_frame_rate, e.g. 30/1")
    parser.add_argument("--out", type=Path, help="write <out>/world, <out>/solution and <out>/SMOKE_SUBMISSION.json")
    parser.add_argument("--world", type=Path, help="write only the world, here (what build.sh does)")
    args = parser.parse_args(argv)
    if (args.out is None) == (args.world is None):
        parser.error("pass exactly one of --out and --world")
    if args.like:
        frames, width, height, fps = probe(args.like)
    elif None in (args.frames, args.width, args.height, args.fps):
        parser.error("pass --like, or all of --frames, --width, --height and --fps")
    else:
        frames, width, height, fps = args.frames, args.width, args.height, args.fps

    world = args.world if args.world else args.out / "world"
    write_world(world, frames, width, height, fps)
    got = probe(world / "render.mp4")
    if got[:3] != (frames, width, height) or Fraction(got[3]) != Fraction(fps):
        raise SystemExit(f"render.mp4 is {got}, expected {(frames, width, height, fps)}")
    if args.out:
        write_solution(args.out / "solution", frames, width, height, fps)
        (args.out / "SMOKE_SUBMISSION.json").write_text(json.dumps({
            "label": LABEL, "frames": frames, "width": width, "height": height, "fps": fps,
            "objects": {"1": "static wall (closed box)", "2": "moving cube (dynamics/cube.npz)"},
            "inputs_read": "video frame count, size and frame rate only",
        }, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"smoke world: {world} ({frames} frames, {width}x{height}, {fps} fps)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
