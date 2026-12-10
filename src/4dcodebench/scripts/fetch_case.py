#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "huggingface_hub>=0.30",
#     "h5py==3.16.0",
#     "hdf5plugin>=4.4",
#     "numpy==2.3.1",
#     "opencv-python-headless==4.10.0.84",
# ]
# ///
"""Download the reference data of a few 4DCodeBench cases, in the upstream layout.

    uv run scripts/fetch_case.py --repo <4DCodeBench checkout> --root <data home> synthetic/B_01 [...]
    uv run scripts/fetch_case.py --repo ... --root ... --rebuild-videos real/internet_21_green_plastic_toy

The upstream `scripts/download_data.py` fetches every case of a kind. This fetches
only the named ones, from the same Hugging Face datasets at the revisions this
adapter was written against, verifies each file against the Hub (the SHA-256 of an
LFS file, the git blob hash of any other file), and unpacks synthetic worlds with the
upstream `unpack` (imported from the checkout, not copied):

    <root>/cases/<kind>/<case>/reference.mp4
    <root>/data/synthetic/<case>/world/                 (worlds/<case>.h5, unpacked)
    <root>/data/real/<case>/annotation/dynamic_mask.npz
    <root>/data/<kind>/<case>/estimates/*               (Dataset-Model-Estimation)
    <root>/provenance/real/<case>.json                  (real cases, see below)

`<root>/SHA256SUMS` then lists every file under cases/, data/ and provenance/ that
this script wrote, for `sha256sum -c` after the data is copied elsewhere. No
authentication is needed; the three datasets are public. Files already in place are
kept.

Real cases are checked against the dataset's `metadata.jsonl`: the video's decoded
frame count, width, height and frame rate must be the ones listed, and the dynamic
mask must be uint8 `(frames, height, width)` at the video's size. The record under
`provenance/` holds the metadata row, the video's ffprobe reading and its SHA-256.

23 real videos are not redistributed (`availability` "script"). With
`--rebuild-videos`, such a video is rebuilt with the dataset's own
`scripts/prepare_videos.py` (and the files it needs), verified against the Hub before
it runs, as the upstream `download_data.py --kind real` does for all 23 at once. It
downloads the clip from its public source (Pexels, Mixkit, Pixabay or YouTube) and
re-encodes it with the local ffmpeg; frame count, frame rate and resolution match the
authors' video exactly, the pixels can differ slightly with the H.264 encoder. The
rebuilt file has no published checksum: its provenance record holds the source
URL, the downloaded source's SHA-256 and the ffmpeg version. Rebuild once and copy
the result, so that every scorer reads the same bytes.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download

SYNTHETIC = ("4DCodeBench/Dataset-Synthetic", "6b634b2ef9e63ffa6b78639c16b6859717423a59")
REAL = ("4DCodeBench/Dataset-Real-World", "2e6f267c94b9a61afd2c82852765758afe838f33")
ESTIMATES = ("4DCodeBench/Dataset-Model-Estimation", "671db39a7ca642005478a2d2cd913a3455e1a235")

REAL_METADATA = "metadata.jsonl"
# the dataset's video preparation: the script and the two files it reads from its own directory
REAL_SCRIPTS = ("scripts/prepare_videos.py", "scripts/tripod_lock.py", "scripts/link_only_clips.json")
# the files Dataset-Model-Estimation holds per case (config/estimates.py of the checkout)
EXPECTED_ESTIMATES = {
    "synthetic": {"semantic_dinov3.npz", "semantic_tips.npz", "geophys_dinov3.npz"},
    "real": {"semantic_dinov3.npz", "semantic_tips.npz", "geophys_dinov3.npz", "flow.h5",
             "tracks.npz", "moge.npz", "depth.h5"},
}
FPS_TOLERANCE = 1e-3   # metadata.jsonl lists the frame rate as a decimal number


class FetchError(SystemExit):
    """A file is missing from the Hub, or differs from it, or fails a check."""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git_blob_sha1(path: Path) -> str:
    """The git object id of a file's content, as the Hub reports a non-LFS file's `blob_id`."""
    data = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def remote_files(api: HfApi, source: tuple[str, str], paths: list[str]) -> dict[str, tuple[int, str, str]]:
    """{path: (size, "sha256" | "git-sha1", digest)} for the files of `paths` at the pinned revision."""
    repo, revision = source
    found = {}
    for info in api.get_paths_info(repo, paths, revision=revision, repo_type="dataset", expand=True):
        if getattr(info, "lfs", None) is not None:
            found[info.path] = (info.size, "sha256", info.lfs.sha256)
        elif getattr(info, "blob_id", None):
            found[info.path] = (info.size, "git-sha1", info.blob_id)
        else:
            raise FetchError(f"{repo}/{info.path}: the Hub gives no checksum for it")
    return found


def list_dir(api: HfApi, source: tuple[str, str], folder: str) -> list[str]:
    repo, revision = source
    return sorted(entry.path for entry in api.list_repo_tree(repo, folder, revision=revision,
                                                             repo_type="dataset")
                  if not hasattr(entry, "tree_id"))


def verify(local: Path, expected: tuple[int, str, str], name: str) -> None:
    size, kind, digest = expected
    actual = sha256(local) if kind == "sha256" else git_blob_sha1(local)
    if local.stat().st_size != size or actual != digest:
        raise FetchError(f"{name}: size or {kind} differs from the Hub")


def fetch(source: tuple[str, str], path: str, expected: tuple[int, str, str], tmp: Path) -> Path:
    repo, revision = source
    local = Path(hf_hub_download(repo, path, revision=revision, repo_type="dataset", local_dir=tmp))
    verify(local, expected, f"{repo}/{path}")
    return local


def place(local: Path, target: Path, written: list[Path]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(local, target)
    written.append(target)


def load_unpack(repo: Path):
    script = repo / "scripts" / "download_data.py"
    if not script.is_file():
        raise FetchError(f"{repo} is not a 4DCodeBench checkout (no scripts/download_data.py)")
    spec = importlib.util.spec_from_file_location("_upstream_download_data", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.unpack


def tool_version(tool: str) -> str:
    if shutil.which(tool) is None:
        raise FetchError(f"{tool} is not on PATH; real cases are checked with ffprobe and rebuilt with ffmpeg")
    return subprocess.run([tool, "-version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]


def probe(video: Path) -> dict:
    """The decoded frame count, size and frame rate of a video's first stream."""
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries", "stream=nb_read_frames,width,height,r_frame_rate,codec_name,pix_fmt",
         "-of", "json", str(video)], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise FetchError(f"{video}: ffprobe failed: {result.stderr.strip()[:500]}")
    stream = json.loads(result.stdout)["streams"][0]
    return {"frames": int(stream["nb_read_frames"]), "width": int(stream["width"]),
            "height": int(stream["height"]), "r_frame_rate": stream["r_frame_rate"],
            "codec": stream.get("codec_name"), "pix_fmt": stream.get("pix_fmt")}


def check_video(reading: dict, row: dict, name: str) -> None:
    fps = float(Fraction(reading["r_frame_rate"]))
    wanted = (row["frames"], row["width"], row["height"])
    got = (reading["frames"], reading["width"], reading["height"])
    if got != wanted or abs(fps - float(row["fps"])) > FPS_TOLERANCE:
        raise FetchError(f"{name}: (frames, width, height, fps) {(*got, fps)} != metadata.jsonl "
                         f"{(*wanted, row['fps'])}")


def check_mask(mask_path: Path, reading: dict, name: str) -> dict:
    import numpy as np

    with np.load(mask_path) as archive:
        if "mask" not in archive.files:
            raise FetchError(f"{name}: dynamic_mask.npz has no `mask` (members {archive.files})")
        mask = archive["mask"]
    shape = (reading["frames"], reading["height"], reading["width"])
    if mask.dtype != np.uint8 or mask.shape != shape:
        raise FetchError(f"{name}: mask {mask.dtype} {mask.shape}, expected uint8 {shape}")
    values = sorted(int(v) for v in np.unique(mask))
    if not set(values) <= {0, 1}:
        raise FetchError(f"{name}: mask values {values}, expected 0 and 1")
    return {"shape": list(mask.shape), "dtype": str(mask.dtype),
            "dynamic_fraction": float(mask.mean()), "frames_with_dynamic_pixels": int((mask.reshape(len(mask), -1).max(1) > 0).sum())}


def real_metadata(api: HfApi, tmp: Path) -> dict[str, dict]:
    info = remote_files(api, REAL, [REAL_METADATA])
    local = fetch(REAL, REAL_METADATA, info[REAL_METADATA], tmp / "meta")
    rows = [json.loads(line) for line in local.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {row["case"]: row for row in rows}


def rebuild_video(api: HfApi, case: str, tmp: Path) -> tuple[Path, dict]:
    """Rebuild a link-only video with the dataset's own prepare_videos.py; return it and its provenance."""
    info = remote_files(api, REAL, list(REAL_SCRIPTS))
    missing = sorted(set(REAL_SCRIPTS) - set(info))
    if missing:
        raise FetchError(f"{REAL[0]}@{REAL[1][:12]} lacks {missing}")
    scripts = tmp / "dataset"
    for path in REAL_SCRIPTS:
        fetch(REAL, path, info[path], scripts)
    clips = json.loads((scripts / "scripts/link_only_clips.json").read_text(encoding="utf-8"))
    clip = next((c for c in clips if c["case"] == case), None)
    if clip is None:
        raise FetchError(f"real/{case}: not in link_only_clips.json")
    downloads, out = tmp / "sources", tmp / "videos"
    command = [sys.executable, str(scripts / "scripts/prepare_videos.py"), "--downloads", str(downloads),
               "--out", str(out), case]
    print(f"real/{case}: rebuilding from {clip['download']}", flush=True)
    result = subprocess.run(command, cwd=scripts / "scripts", check=False)
    video = out / f"{case}.mp4"
    if result.returncode != 0 or not video.is_file():
        raise FetchError(f"real/{case}: prepare_videos.py failed (exit status {result.returncode})")
    source = downloads / clip["file"]
    return video, {
        "rebuilt": True,
        "source_page": clip.get("page"),
        "source_download": clip["download"],
        "source_file": clip["file"],
        "source_sha256": sha256(source) if source.is_file() else None,
        "source_bytes": source.stat().st_size if source.is_file() else None,
        "steps": clip["steps"],
        "dataset_scripts": {path: info[path][2] for path in REAL_SCRIPTS},
        "ffmpeg": tool_version("ffmpeg"),
        "note": "no published checksum for a rebuilt video; frame count, frame rate and resolution "
                "match the authors' video, pixels can differ slightly with the H.264 encoder",
    }


def fetch_case(api: HfApi, root: Path, kind: str, case: str, unpack, tmp: Path,
               rebuild_videos: bool = False, metadata: dict[str, dict] | None = None) -> list[Path]:
    written: list[Path] = []
    source = SYNTHETIC if kind == "synthetic" else REAL
    video = root / "cases" / kind / case / "reference.mp4"
    provenance: dict = {}
    row = None
    if kind == "real":
        row = (metadata or {}).get(case)
        if row is None:
            raise FetchError(f"real/{case}: not in {REAL[0]}@{REAL[1][:12]}/{REAL_METADATA}")
        if row["availability"] == "script" and not video.exists() and not rebuild_videos:
            raise FetchError(f"real/{case}: the authors do not redistribute this video; pass --rebuild-videos to "
                             "rebuild it from its public source with the dataset's prepare_videos.py")
        tool_version("ffprobe")
    wanted = {}
    if not video.exists() and not (row and row["availability"] == "script"):
        wanted[f"videos/{case}.mp4"] = video
    if kind == "real":
        wanted[f"annotations/{case}/dynamic_mask.npz"] = root / "data/real" / case / "annotation/dynamic_mask.npz"
    world = root / "data/synthetic" / case / "world"
    if kind == "synthetic" and not world.exists():
        wanted[f"worlds/{case}.h5"] = None
    info = remote_files(api, source, list(wanted)) if wanted else {}
    missing = sorted(set(wanted) - set(info))
    if missing:
        raise FetchError(f"{kind}/{case}: not in {source[0]}@{source[1][:12]}: {missing}")
    for path, target in wanted.items():
        if target is not None and target.exists():
            continue
        local = fetch(source, path, info[path], tmp)
        if target is None:                       # the packed world
            unpack(local, world)
            local.unlink()
            written.extend(sorted(p for p in world.rglob("*") if p.is_file()))
        else:
            place(local, target, written)

    if row is not None and row["availability"] == "script" and not video.exists():
        built, provenance = rebuild_video(api, case, tmp)
        place(built, video, written)

    estimates = list_dir(api, ESTIMATES, f"{kind}/{case}")
    names = {path.rsplit("/", 1)[1] for path in estimates}
    if names != EXPECTED_ESTIMATES[kind]:
        raise FetchError(f"{kind}/{case}: estimates in {ESTIMATES[0]}@{ESTIMATES[1][:12]} are {sorted(names)}, "
                         f"expected {sorted(EXPECTED_ESTIMATES[kind])}")
    info = remote_files(api, ESTIMATES, estimates)
    for path in estimates:
        target = root / "data" / kind / case / "estimates" / path.rsplit("/", 1)[1]
        if not target.exists():
            place(fetch(ESTIMATES, path, info[path], tmp), target, written)

    if row is not None:
        reading = probe(video)
        check_video(reading, row, f"real/{case}")
        mask = check_mask(root / "data/real" / case / "annotation/dynamic_mask.npz", reading, f"real/{case}")
        record_path = root / "provenance" / "real" / f"{case}.json"
        previous = json.loads(record_path.read_text(encoding="utf-8")) if record_path.is_file() else {}
        if "rebuilt" not in provenance:
            provenance = previous.get("video_provenance") or {"rebuilt": False, "hub": f"{REAL[0]}@{REAL[1]}"}
        record = {
            "case": f"real/{case}",
            "dataset": f"{REAL[0]}@{REAL[1]}",
            "estimates": f"{ESTIMATES[0]}@{ESTIMATES[1]}",
            "metadata": row,
            "video_sha256": sha256(video),
            "video_probe": reading,
            "video_provenance": provenance,
            "mask": mask,
            "estimate_files": sorted(names),
        }
        if record != previous:
            record_path.parent.mkdir(parents=True, exist_ok=True)
            record_path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
            written.append(record_path)
    return written


def update_sums(root: Path, written: list[Path]) -> Path:
    sums = root / "SHA256SUMS"
    entries = {}
    if sums.exists():
        for line in sums.read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ", 1)
            entries[name] = digest
    for path in written:
        entries[path.relative_to(root).as_posix()] = sha256(path)
    sums.write_text("".join(f"{entries[name]}  {name}\n" for name in sorted(entries)),
                    encoding="utf-8", newline="\n")
    return sums


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, required=True, help="4DCodeBench checkout (for its unpack)")
    parser.add_argument("--root", type=Path, required=True, help="data home: receives cases/ and data/")
    parser.add_argument("--rebuild-videos", action="store_true",
                        help="rebuild a real video the authors do not redistribute from its public source")
    parser.add_argument("cases", nargs="+", help="<kind>/<case>, e.g. synthetic/B_01")
    args = parser.parse_args(argv)

    keys = []
    for key in args.cases:
        kind, _, case = key.partition("/")
        if kind not in ("synthetic", "real") or not case:
            parser.error(f"expected <kind>/<case>, got {key!r}")
        keys.append((kind, case))
    unpack = load_unpack(args.repo.resolve())
    root = args.root.resolve()
    api = HfApi()
    written: list[Path] = []
    with tempfile.TemporaryDirectory() as tmp:
        metadata = real_metadata(api, Path(tmp)) if any(kind == "real" for kind, _ in keys) else None
    try:
        for kind, case in keys:
            with tempfile.TemporaryDirectory() as tmp:
                new = fetch_case(api, root, kind, case, unpack, Path(tmp), args.rebuild_videos, metadata)
            written.extend(new)
            print(f"{kind}/{case}: {len(new)} files written")
    finally:
        if written:
            print(f"checksums: {update_sums(root, written)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
