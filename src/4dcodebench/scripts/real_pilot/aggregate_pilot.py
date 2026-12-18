#!/usr/bin/env python3
"""Summarise the real-world pilot from its per-case reports.

    python scripts/real_pilot/aggregate_pilot.py --out <$OUT> --cases "real/a real/b ..." --variants "smoke empty shortvideo nodynamics invalidworld"

Reads $OUT/cases/<case>/{*.ok, *.failed, verify-<variant>.json} and writes
$OUT/summary.json, $OUT/summary.md and $OUT/results.csv (one row per case, variant and
reward key: the original and Harbor readings, the Harbor reward). Exit status 1 when
any case or pair did not pass, so a missing or failed stage is never reported as done.

Coverage is reported, not required: which reading states (number, not_applicable,
excluded, error, uncomputable) each reward key reached on the real cases, and whether the
four real-only metrics (flow_distribution, track2d_dtw, depth_error, uni3d_moge_scene)
were computed as numbers on at least one case.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

ADAPTER = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ADAPTER / "src"))

from harbor_4dcodebench.rewards import REWARD_KEYS  # noqa: E402

REAL_ONLY = ("flow_distribution", "track2d_dtw", "depth_error", "uni3d_moge_scene")
STAGES = ("integrity", "task", "submissions", "origdata")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cases", required=True)
    parser.add_argument("--variants", required=True)
    args = parser.parse_args(argv)
    cases, variants = args.cases.split(), args.variants.split()

    summary: dict = {"cases": {}, "pairs": [], "coverage": {}, "problems": []}
    coverage: dict[str, set] = defaultdict(set)
    rows = []
    for key in cases:
        name = key.split("/", 1)[1]
        directory = args.out / "cases" / name
        stages = {}
        for stage in (*STAGES, *(f"{kind}-{v}" for v in variants for kind in ("original", "harbor", "verify")),
                      "postcheck", "done"):
            if (directory / f"{stage}.failed").is_file():
                stages[stage] = "FAILED: " + (directory / f"{stage}.failed").read_text(encoding="utf-8").strip()
            elif (directory / f"{stage}.ok").is_file():
                stages[stage] = "ok"
            else:
                stages[stage] = "not run"
        complete = stages["done"] == "ok" and all(v == "ok" for v in stages.values())
        summary["cases"][key] = {"complete": complete, "stages": stages}
        if not complete:
            summary["problems"].append(f"{key}: " + "; ".join(f"{s} {v}" for s, v in stages.items() if v != "ok"))
        for variant in variants:
            report_path = directory / f"verify-{variant}.json"
            if not report_path.is_file():
                continue
            report = json.loads(report_path.read_text(encoding="utf-8"))
            summary["pairs"].append({
                "case": key, "variant": variant, "passed": report["passed"],
                "status": report["status"], "gate_failure": report["gate_failure"],
                "failed_checks": {k: v for k, v in report["checks"].items() if v},
                "states": report["states"], "harbor_reward": report["harbor_reward"],
                "detail_keys_differing": report["detail_keys_differing"],
            })
            if not report["passed"]:
                summary["problems"].append(f"{key} {variant}: pair failed: {list(k for k, v in report['checks'].items() if v)}")
            by_key = {row["key"]: row for row in report["rows"]}
            for reward_key in REWARD_KEYS:
                coverage[reward_key].add(report["states"][reward_key])
                row = by_key.get(reward_key, {})
                rows.append({"case": key, "variant": variant, "key": reward_key,
                             "original": row.get("original"), "harbor": row.get("harbor"),
                             "abs_diff": row.get("abs_diff"),
                             "cause": row.get("cause_original"),
                             "harbor_reward": (report["harbor_reward"] or {}).get(reward_key)})

    summary["coverage"] = {key: sorted(states) for key, states in coverage.items()}
    summary["real_only_computed"] = {key: "number" in coverage.get(key, set()) for key in REAL_ONLY}
    expected_pairs = len(cases) * len(variants)
    passed_pairs = sum(pair["passed"] for pair in summary["pairs"])
    summary["pairs_passed"] = f"{passed_pairs}/{expected_pairs}"
    summary["passed"] = not summary["problems"] and passed_pairs == expected_pairs
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with (args.out / "results.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["case"])
        writer.writeheader()
        writer.writerows(rows)

    lines = ["# 4DCodeBench real-world pilot: original scorer vs Harbor verifier", "",
             "Diagnostic submissions only (placeholder scenes, not oracles, no agent).", "",
             f"Pairs passed: **{summary['pairs_passed']}**; overall: **{'PASSED' if summary['passed'] else 'NOT PASSED'}**", "",
             "| case | variant | passed | status | gate failure | failed checks |", "|---|---|---|---|---|---|"]
    for pair in summary["pairs"]:
        lines.append(f"| {pair['case']} | {pair['variant']} | {pair['passed']} | {pair['status']} | "
                     f"{pair['gate_failure'] or ''} | {', '.join(pair['failed_checks']) or ''} |")
    lines += ["", "## Reading states reached per reward key", "", "| key | states |", "|---|---|"]
    lines += [f"| {key} | {', '.join(summary['coverage'].get(key, []))} |" for key in REWARD_KEYS]
    lines += ["", "Real-only metrics computed as a number on at least one case: "
              + ", ".join(f"{k} {'yes' if v else 'NO'}" for k, v in summary["real_only_computed"].items()), ""]
    if summary["problems"]:
        lines += ["## Problems", ""] + [f"- {p}" for p in summary["problems"]] + [""]
    (args.out / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
