#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy==2.3.1"]
# ///
"""Derive a deliberately DEFECTIVE diagnostic submission from a smoke submission.

    uv run scripts/real_pilot/derive_submission.py --smoke <dir>/smoke --variant <variant> --out <dir>/<variant>

Each variant takes one of the scorer's gate paths that the smoke (both gates open) and the
empty submission (`no_video`) do not, so that the original scorer and the Harbor verifier
are compared on it too. Like the smoke submission, none of them is a reconstruction or an
oracle, and none reads anything of the case but the reference video's frame count, size
and frame rate (through the smoke submission's own record).

    shortvideo    the smoke scene rendered with one frame fewer than the reference:
                  the video gate closes with `video_mismatch`, every metric is `error`
    nodynamics    the smoke submission without world/dynamics/: the video gate opens,
                  the world gate closes with `no_world`; the render-side metrics are
                  computed and the geometry metrics are `error`
    invalidworld  the smoke submission with the static wall (meshes/1.npz, listed by no
                  dynamics/ archive) moved by 1 cm at its second frame: the video gate
                  opens, the world gate closes with `invalid_world` (upstream's static rule)

Writes <out>/world, <out>/solution and <out>/DIAGNOSTIC_SUBMISSION.json (the label, the
variant, what was changed and the gate verdict `check_submission.py --expect` checks).
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import shutil
import sys
import zipfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
LABEL = ("4DCodeBench DIAGNOSTIC DEFECTIVE SUBMISSION (placeholder scene with a deliberate defect; "
         "not a reconstruction, not an oracle)")
# variant -> (which gate closes, the upstream cause it must report)
EXPECTED = {
    "shortvideo": ("video", "video_mismatch"),
    "nodynamics": ("world", "no_world"),
    "invalidworld": ("world", "invalid_world"),
}
CHANGES = {
    "shortvideo": "the smoke scene rendered with one frame fewer than the reference video",
    "nodynamics": "world/dynamics/ removed",
    "invalidworld": "static object meshes/1.npz moved by +0.01 m along x at its second frame",
}


def smoke_world():
    spec = importlib.util.spec_from_file_location("_smoke_world", HERE / "smoke_world.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rewrite_npz(path: Path, change) -> None:
    """Rewrite an .npz archive with `change(arrays)` applied, keeping every other array as is."""
    with np.load(path) as archive:
        arrays = {name: archive[name] for name in archive.files}
    change(arrays)
    buffer = io.BytesIO()
    np.savez_compressed(buffer, **arrays)
    path.write_bytes(buffer.getvalue())
    with zipfile.ZipFile(path) as check:          # a valid archive with the same names
        assert sorted(n.removesuffix(".npy") for n in check.namelist()) == sorted(arrays)


def derive(smoke: Path, variant: str, out: Path) -> dict:
    if variant not in EXPECTED:
        raise SystemExit(f"--variant is one of {sorted(EXPECTED)}, not {variant!r}")
    record_path = smoke / "SMOKE_SUBMISSION.json"
    if not record_path.is_file():
        raise SystemExit(f"{smoke} is not a smoke submission (no SMOKE_SUBMISSION.json)")
    smoke_record = json.loads(record_path.read_text(encoding="utf-8"))
    if out.exists():
        raise SystemExit(f"{out} exists")
    out.mkdir(parents=True)
    frames, width, height, fps = (smoke_record[k] for k in ("frames", "width", "height", "fps"))

    if variant == "shortvideo":
        module = smoke_world()
        module.write_world(out / "world", frames - 1, width, height, fps)
        module.write_solution(out / "solution", frames - 1, width, height, fps)
        got = module.probe(out / "world" / "render.mp4")
        if got[0] != frames - 1:
            raise SystemExit(f"render.mp4 has {got[0]} frames, expected {frames - 1}")
    else:
        shutil.copytree(smoke / "world", out / "world")
        shutil.copytree(smoke / "solution", out / "solution")
        if variant == "nodynamics":
            shutil.rmtree(out / "world" / "dynamics")
        else:
            def move(arrays):
                name = "vertices_0001"
                if name not in arrays:
                    raise SystemExit(f"meshes/1.npz has no {name}")
                arrays[name] = (arrays[name] + np.array([0.01, 0.0, 0.0], dtype=np.float32)).astype(np.float32)
            rewrite_npz(out / "world" / "meshes" / "1.npz", move)
        (out / "solution" / "build.sh").chmod(0o755)

    gate, cause = EXPECTED[variant]
    record = {
        "label": LABEL,
        "variant": variant,
        "derived_from": "smoke submission (smoke_world.py)",
        "change": CHANGES[variant],
        "expected_gate": {"closed": gate, "cause": cause},
        "frames": frames - 1 if variant == "shortvideo" else frames,
        "reference_frames": frames, "width": width, "height": height, "fps": fps,
        "inputs_read": "video frame count, size and frame rate only",
    }
    (out / "DIAGNOSTIC_SUBMISSION.json").write_text(json.dumps(record, indent=2) + "\n",
                                                    encoding="utf-8", newline="\n")
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--smoke", type=Path, required=True, help="a smoke_world.py --out directory")
    parser.add_argument("--variant", required=True, choices=sorted(EXPECTED))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    record = derive(args.smoke, args.variant, args.out)
    print(f"{args.variant}: {record['change']}; expected: {record['expected_gate']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
