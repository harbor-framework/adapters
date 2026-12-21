import argparse
import json
import os
import stat
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def office(operation, source, destination):
    subprocess.run(
        ["/usr/bin/python3", "/opt/ssb2/office.py", operation, source, destination],
        timeout=300,
        check=True,
    )


def _check_regular_submission(path: Path) -> str | None:
    """Return None for a regular non-symlink file, a rejection reason for symlinks/special files,
    or 'MISSING' when the path does not exist at all."""
    for ancestor in (path.parent,):
        if ancestor.is_symlink():
            return "Symlinked output directory not allowed"
    if path.is_symlink():
        return "Symlinked submission not allowed"
    if not os.path.lexists(path):
        return "MISSING"
    try:
        mode = path.lstat().st_mode
    except OSError:
        return "MISSING"
    if not stat.S_ISREG(mode):
        return "Non-regular submission file not allowed"
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("/workspace/output/answer.xlsx"))
    parser.add_argument("--logs", type=Path, default=Path("/logs/verifier"))
    parser.add_argument(
        "--visual-backend", choices=("portable", "libreoffice", "excel"), default="portable"
    )
    args = parser.parse_args()
    args.logs.mkdir(parents=True, exist_ok=True)
    (args.logs / "reward.txt").unlink(missing_ok=True)
    (args.logs / "details.json").unlink(missing_ok=True)
    record = json.loads((HERE / "record.json").read_text())
    visual = record["category"] == "Visualization"

    candidate = args.output
    rejection = None
    if visual:
        png_cand = args.output.with_suffix(".png")
        png_status = _check_regular_submission(png_cand)
        if png_status is None:
            candidate = png_cand
        elif png_status != "MISSING":
            rejection = png_status

    if rejection is None:
        cand_status = _check_regular_submission(candidate)
        if cand_status == "MISSING":
            rejection = "Missing chart or workbook" if visual else "Missing answer.xlsx"
        elif cand_status is not None:
            rejection = cand_status

    if rejection is not None:
        reward, details = 0.0, {"reason": rejection}
    else:
        with tempfile.TemporaryDirectory() as tmp:
            if visual:
                from visual import evaluate

                reward, details = evaluate(
                    record, candidate.resolve(), Path(tmp), office, args.visual_backend
                )
            else:
                from numeric import evaluate

                reward, details = evaluate(record, candidate.resolve(), Path(tmp), office)
    (args.logs / "details.json").write_text(json.dumps(details, ensure_ascii=False, indent=2))
    (args.logs / "reward.txt").write_text(f"{reward}\n")


if __name__ == "__main__":
    main()
