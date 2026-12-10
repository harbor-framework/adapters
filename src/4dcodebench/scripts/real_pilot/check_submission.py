#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy==2.3.1"]
# ///
"""Check one submission (world/ + solution/) with the upstream code, on the CPU.

    uv run scripts/real_pilot/check_submission.py --upstream <4DCodeBench checkout> \\
        --workspace <dir holding world/ and solution/> --reference <case reference.mp4> [--json out.json]

Runs, from the checkout and unmodified:

    checker.check.check_world, checker.solution.check_solution, checker.solution.check_links
        what the agent-side `python -m checker` reports
    scorer.gate.gates(workspace, reference)
        the scorer's own video gate (decode, then (F, H, W, fps) against the reference)
        and world gate (required entries, scorer.validation.check_links / check_world)

Exit status 0 when the submission takes the expected gate path, 1 otherwise. `--expect`:

    open            (default) the checker reports no violation and both gates are open
    no_video        the video gate closes with no_video (the empty submission;
                    `--expect-closed` is the same)
    video_mismatch  the video gate closes with video_mismatch (derive_submission.py shortvideo)
    no_world        the video gate opens and the world gate closes with no_world (nodynamics)
    invalid_world   the video gate opens and the world gate closes with invalid_world
                    (invalidworld)

Needs numpy and ffmpeg/ffprobe; no GPU, no model.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

VIDEO_CAUSES = ("no_video", "video_mismatch")
WORLD_CAUSES = ("no_world", "invalid_world")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--expect", choices=("open", *VIDEO_CAUSES, *WORLD_CAUSES), default=None,
                        help="the gate path the submission must take (default: open)")
    parser.add_argument("--expect-closed", action="store_true",
                        help="same as --expect no_video (an empty submission)")
    args = parser.parse_args(argv)
    if args.expect_closed and args.expect not in (None, "no_video"):
        parser.error("--expect-closed is --expect no_video")
    expect = "no_video" if args.expect_closed else (args.expect or "open")

    sys.path.insert(0, str(args.upstream.resolve()))
    from checker.check import check_world as checker_world
    from checker.solution import check_links as checker_links
    from checker.solution import check_solution
    from scorer.gate import gates

    workspace = args.workspace.resolve()
    world, solution = workspace / "world", workspace / "solution"
    checker = (checker_links(world) + checker_links(solution)
               + (checker_world(world) if world.is_dir() else ["world: path is required"])
               + check_solution(solution))
    # Windows file systems have no executable bit, so os.stat never reports one for build.sh;
    # that one check is left to a Linux host (the VM runs this script again).
    unverifiable = [v for v in checker if os.name == "nt" and v.endswith("build.sh: must be executable")]
    checker = [v for v in checker if v not in unverifiable]
    dimensions, video_gate, world_gate = gates(workspace, args.reference.resolve())
    report = {
        "workspace": str(workspace),
        "reference": str(args.reference.resolve()),
        "checker_violations": checker,
        "unverifiable_on_this_os": unverifiable,
        "video_dimensions": [str(value) for value in dimensions] if dimensions else None,
        "video_gate": video_gate,
        "world_gate": world_gate,
    }
    if expect in VIDEO_CAUSES:
        passed = not video_gate["ok"] and video_gate["error"] == expect
    elif expect in WORLD_CAUSES:
        passed = video_gate["ok"] and bool(world_gate) and not world_gate["ok"] and world_gate["error"] == expect
    else:
        passed = not checker and video_gate["ok"] and bool(world_gate and world_gate["ok"])
    report["expected"] = expect
    report["passed"] = passed
    text = json.dumps(report, indent=2)
    if args.json:
        args.json.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
