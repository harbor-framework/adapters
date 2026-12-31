"""Render the final layout again and compare it with the target image."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

CONFIG = Path("/app/output/config.json")
GENERATED = Path("/app/output/generated_components")
TARGET = Path("/app/data/layout.png")


def report(code, error, identical=None, total=None):
    result = {
        "ok": error is None,
        "identical_pixels": identical,
        "total_pixels": total,
        "match_fraction": None if total is None else identical / total,
        "error": error,
    }
    print(json.dumps(result))
    return code


def verify():
    from PIL import Image, ImageChops

    if not TARGET.is_file() or not CONFIG.is_file():
        return report(2, "INPUT_MISSING")
    with tempfile.TemporaryDirectory() as directory:
        rendered = Path(directory) / "render.png"
        command = [sys.executable, "/app/render.py", str(CONFIG), str(rendered)]
        command += ["--assets-dir", "/app/data", "--generated-dir", str(GENERATED)]
        result = subprocess.run(command, cwd="/app", capture_output=True)
        if result.returncode or not rendered.is_file():
            return report(2, "RENDER_FAILED")
        images = []
        for path in (TARGET, rendered):
            try:
                with Image.open(path) as image:
                    images.append(image.convert("RGBA"))
            except Exception:
                return report(2, "INVALID_IMAGE")
    target, actual = images
    if target.size != actual.size:
        return report(1, "DIMENSION_MISMATCH")
    red, green, blue, alpha = ImageChops.difference(target, actual).split()
    largest = ImageChops.lighter(
        ImageChops.lighter(red, green), ImageChops.lighter(blue, alpha)
    )
    identical, total = largest.histogram()[0], target.width * target.height
    if identical / total < 0.98:
        return report(1, "PIXEL_THRESHOLD", identical, total)
    return report(0, None, identical, total)


if __name__ == "__main__":
    try:
        status = verify()
    except Exception:
        status = report(2, "VERIFY_FAILED")
    sys.exit(status)
