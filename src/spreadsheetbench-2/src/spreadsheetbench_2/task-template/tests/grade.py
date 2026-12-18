import argparse
import json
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
    if visual and args.output.with_suffix(".png").is_file():
        args.output = args.output.with_suffix(".png")
    if not args.output.is_file():
        reward, details = (
            0.0,
            {"reason": "Missing chart or workbook" if visual else "Missing answer.xlsx"},
        )
    else:
        with tempfile.TemporaryDirectory() as tmp:
            if visual:
                from visual import evaluate

                reward, details = evaluate(
                    record, args.output.resolve(), Path(tmp), office, args.visual_backend
                )
            else:
                from numeric import evaluate

                reward, details = evaluate(record, args.output.resolve(), Path(tmp), office)
    (args.logs / "details.json").write_text(json.dumps(details, ensure_ascii=False, indent=2))
    (args.logs / "reward.txt").write_text(f"{reward}\n")


if __name__ == "__main__":
    main()
