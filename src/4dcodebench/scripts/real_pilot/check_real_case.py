#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["h5py==3.16.0", "hdf5plugin>=4.4", "numpy==2.3.1"]
# ///
"""Check the downloaded data of one real 4DCodeBench case, on the CPU.

    uv run scripts/real_pilot/check_real_case.py --upstream <4DCodeBench checkout> \\
        --data-home <dir with cases/, data/, SHA256SUMS, provenance/> real/<case> [--json out.json]

Checks, failing on the first category that is wrong:

    checksums    every file of the case is listed in <data home>/SHA256SUMS (written by
                 scripts/fetch_case.py from the Hub's checksums) and matches it, and no
                 file of the case is unlisted
    video        reference.mp4 decodes (ffmpeg, every frame, as the scorer's video gate)
                 and its (frames, width, height, fps) are those of provenance/real/<case>.json,
                 i.e. of the dataset's metadata.jsonl
    annotation   annotation/dynamic_mask.npz: `mask` uint8 (F, H, W) of 0 and 1
    estimates    the seven files of Dataset-Model-Estimation, each with the shape the
                 checkout's config/estimates.py documents for this video: flow (F'-1, H, W, 2)
                 and valid (F'-1, H, W); tracks (Q, F', 2) and visible (Q, F'); moge points
                 (H, W, 3) and mask (H, W); semantic and geophys (F', D); depth disparity
                 (F', h, w) with shape [F, H, W]; F' = config.sampling.sampled_length(F),
                 and each archive's `stride` = config.sampling.stride_for(F)

Prints a JSON report; exit status 1 when any check fails.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import h5py
import hdf5plugin  # noqa: F401  (registers the filters the estimates are compressed with)
import numpy as np


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def video_reading(video: Path) -> dict:
    decoded = subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-nostdin", "-threads", "1", "-i", str(video),
                              "-map", "0:v:0", "-f", "null", "-"], capture_output=True, text=True, check=False)
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                            "-show_entries", "stream=nb_read_frames,width,height,r_frame_rate",
                            "-of", "json", str(video)], capture_output=True, text=True, check=True)
    stream = json.loads(probe.stdout)["streams"][0]
    return {"decodes": decoded.returncode == 0 and not decoded.stderr.strip(),
            "decode_error": decoded.stderr.strip()[:500],
            "frames": int(stream["nb_read_frames"]), "width": int(stream["width"]),
            "height": int(stream["height"]), "r_frame_rate": stream["r_frame_rate"]}


def scalar(value):
    value = np.asarray(value)
    return value.item() if value.ndim == 0 else value.tolist()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--data-home", type=Path, required=True)
    parser.add_argument("case", help="real/<case>")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    sys.path.insert(0, str(args.upstream.resolve()))
    from config.sampling import sampled_length, stride_for

    kind, _, name = args.case.partition("/")
    if kind != "real" or not name:
        parser.error("expected real/<case>")
    home = args.data_home.resolve()
    problems: list[str] = []
    report: dict = {"case": args.case, "data_home": str(home)}

    # checksums
    sums = {}
    for line in (home / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, path = line.split("  ", 1)
        sums[path] = digest
    prefixes = (f"cases/real/{name}/", f"data/real/{name}/", f"provenance/real/{name}.json")
    listed = {path: digest for path, digest in sums.items() if path.startswith(prefixes)}
    on_disk = sorted(p.relative_to(home).as_posix()
                     for root in (home / "cases/real" / name, home / "data/real" / name)
                     for p in root.rglob("*") if p.is_file())
    on_disk += [f"provenance/real/{name}.json"] if (home / "provenance/real" / f"{name}.json").is_file() else []
    for path in sorted(set(listed) | set(on_disk)):
        if path not in listed:
            problems.append(f"checksums: {path} is not in SHA256SUMS")
        elif path not in on_disk:
            problems.append(f"checksums: {path} is in SHA256SUMS but missing")
        elif sha256(home / path) != listed[path]:
            problems.append(f"checksums: {path} differs from SHA256SUMS")
    report["checksummed_files"] = len(listed)

    # video against the dataset metadata recorded by fetch_case.py
    record = json.loads((home / "provenance/real" / f"{name}.json").read_text(encoding="utf-8"))
    row = record["metadata"]
    video = video_reading(home / "cases/real" / name / "reference.mp4")
    report["video"] = video
    report["metadata"] = {key: row[key] for key in ("dataset", "availability", "frames", "width", "height", "fps")}
    report["rebuilt"] = bool(record["video_provenance"].get("rebuilt"))
    if not video["decodes"]:
        problems.append(f"video: does not decode: {video['decode_error']}")
    fps = float(Fraction(video["r_frame_rate"]))
    if (video["frames"], video["width"], video["height"]) != (row["frames"], row["width"], row["height"]) \
            or abs(fps - float(row["fps"])) > 1e-3:
        problems.append(f"video: {video} does not match metadata.jsonl {report['metadata']}")
    frames, height, width = video["frames"], video["height"], video["width"]
    sampled, stride = sampled_length(frames), stride_for(frames)
    report["sampled_frames"], report["stride"] = sampled, stride

    # annotation
    with np.load(home / "data/real" / name / "annotation/dynamic_mask.npz") as archive:
        mask = archive["mask"]
    report["annotation"] = {"shape": list(mask.shape), "dtype": str(mask.dtype),
                            "dynamic_fraction": float(mask.mean())}
    if mask.dtype != np.uint8 or mask.shape != (frames, height, width) or not set(np.unique(mask)) <= {0, 1}:
        problems.append(f"annotation: mask {mask.dtype} {mask.shape}, expected uint8 {(frames, height, width)} of 0/1")

    # estimates
    est = home / "data/real" / name / "estimates"
    shapes: dict = {}

    def expect(label: str, got, want) -> None:
        shapes[label] = list(got) if isinstance(got, tuple) else got
        if tuple(got) != tuple(want):
            problems.append(f"estimates: {label} is {tuple(got)}, expected {tuple(want)}")

    def expect_stride(label: str, value) -> None:
        if int(scalar(value)) != stride:
            problems.append(f"estimates: {label} stride {scalar(value)}, expected {stride}")

    with h5py.File(est / "flow.h5", "r") as h:
        expect("flow.flow", h["flow"].shape, (sampled - 1, height, width, 2))
        expect("flow.valid", h["valid"].shape, (sampled - 1, height, width))
        expect_stride("flow", h["stride"][()])
    with h5py.File(est / "depth.h5", "r") as h:
        disparity = h["disparity"].shape
        shapes["depth.disparity"] = list(disparity)
        if disparity[0] != sampled or len(disparity) != 3:
            problems.append(f"estimates: depth.disparity {disparity}, expected ({sampled}, h, w)")
        expect("depth.shape", tuple(int(v) for v in h["shape"][()]), (frames, height, width))
        expect_stride("depth", h["stride"][()])
    with np.load(est / "tracks.npz") as z:
        queries = z["tracks"].shape[0]
        expect("tracks.tracks", z["tracks"].shape, (queries, sampled, 2))
        expect("tracks.visible", z["visible"].shape, (queries, sampled))
        expect("tracks.shape", tuple(int(v) for v in z["shape"]), (frames, height, width))
        expect_stride("tracks", z["stride"])
    with np.load(est / "moge.npz") as z:
        expect("moge.points", z["points"].shape, (height, width, 3))
        expect("moge.mask", z["mask"].shape, (height, width))
        expect("moge.shape", tuple(int(v) for v in z["shape"]), (height, width))
    for archive, key in (("semantic_dinov3.npz", "embeddings"), ("semantic_tips.npz", "embeddings"),
                         ("geophys_dinov3.npz", "trajectory")):
        with np.load(est / archive) as z:
            got = z[key].shape
            shapes[f"{archive}.{key}"] = list(got)
            if got[0] != sampled:
                problems.append(f"estimates: {archive} {key} {got}, expected ({sampled}, D)")
            expect_stride(archive, z["stride"])
    report["estimate_shapes"] = shapes
    report["problems"] = problems
    report["passed"] = not problems
    text = json.dumps(report, indent=2)
    if args.json:
        args.json.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
