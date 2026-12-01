"""Render the same XLSX submissions on Excel and LibreOffice before calling a judge."""

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import tempfile
from pathlib import Path


def capture(options):
    sys.path.insert(0, str(options.grader_dir.resolve()))
    from judge import ChartImageExporter, detect_spreadsheet_app
    from visual import attached_chart_count, fallback_sunburst

    if options.backend == "excel":
        if detect_spreadsheet_app() != "Excel.Application":
            raise RuntimeError("Excel replay requires desktop Microsoft Excel")
        from win32com.client import DispatchEx

        app = DispatchEx("Excel.Application")
        try:
            renderer = f"Microsoft Excel {app.Version} build {app.Build}"
        finally:
            app.Quit()
    else:
        renderer = subprocess.check_output(["soffice", "--version"], text=True).strip()
    options.out.mkdir(parents=True, exist_ok=True)
    tasks = {}
    for file in sorted(options.submissions.glob("*/answer.xlsx")):
        name = file.parent.name
        dest = options.out / name
        expected = attached_chart_count(file)
        method = "excel" if options.backend == "excel" else "libreoffice"
        # Publish each render into a fresh directory so older PNGs cannot mask failures.
        if dest.exists():
            raise FileExistsError(f"Choose a fresh output directory: {dest}")
        with tempfile.TemporaryDirectory(dir=options.out) as tmp:
            staging = Path(tmp) / "charts"
            staging.mkdir()
            if options.backend == "excel":
                exporter = ChartImageExporter(str(staging))
                try:
                    images = [
                        Path(p) for p in exporter.export_charts(str(file.resolve()), prefix="chart")
                    ]
                finally:
                    exporter.close()
            else:
                subprocess.run(
                    [
                        "/usr/bin/python3",
                        options.grader_dir / "office.py",
                        "charts",
                        file.resolve(),
                        staging.resolve(),
                    ],
                    check=True,
                    timeout=300,
                )
                images = sorted(staging.glob("chart-*.png"))
                if options.backend == "portable" and not images and expected == 1:
                    chart = staging / "chart-001.png"
                    fallback_sunburst(file, chart)
                    images = [chart]
                    method = "ooxml-sunburst"
            names = [p.name for p in images if p.is_file() and p.stat().st_size]
            staging.rename(dest)
        tasks[name] = {
            "renderer": method,
            "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
            "attached": expected,
            "images": names,
            "complete": len(names) == expected and expected > 0,
        }
    if not tasks:
        raise ValueError("Expected a directory with task-name/answer.xlsx submissions")
    report = {
        "backend": options.backend,
        "platform": platform.platform(),
        "renderer": renderer,
        "tasks": tasks,
    }
    (options.out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def compare(a, b):
    left, right = (json.loads(path.read_text(encoding="utf-8"))["tasks"] for path in (a, b))
    if not left or left.keys() != right.keys():
        raise ValueError("Task sets differ or are empty")
    for name, row in sorted(left.items()):
        other = right[name]
        if (row["sha256"], row["attached"]) != (other["sha256"], other["attached"]):
            raise ValueError(f"Different submissions or declared chart counts for {name}")
        print(
            f"{name}: {len(row['images'])} / {len(other['images'])} rendered, {row['attached']} attached"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("capture")
    run.add_argument(
        "--grader-dir", required=True, type=Path, help="tests/ of any generated visual task"
    )
    run.add_argument("--submissions", required=True, type=Path)
    run.add_argument("--backend", choices=("portable", "libreoffice", "excel"), required=True)
    run.add_argument("--out", required=True, type=Path)
    diff = commands.add_parser("compare")
    diff.add_argument("left", type=Path)
    diff.add_argument("right", type=Path)
    args = parser.parse_args()
    if args.command == "capture":
        capture(args)
    else:
        compare(args.left, args.right)
