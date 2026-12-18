#!/usr/bin/env python3
"""Checks and summary of the synthetic rerun (run_synthetic.sh).

    python scripts/real_pilot/summarize_synthetic.py world --reference <world> --submitted <world> [--json <file>]
    python scripts/real_pilot/summarize_synthetic.py summary --out <$SYNTHETIC_OUT> --data-home <$SYNTHETIC_HOME> \
        --cases "B_09 ... B_01" [--memory-mb 65536]

`world` compares the world Harbor handed to the verifier with the pristine reference world:
the same directories and files, byte for byte. The one difference allowed is the empty
`dynamics/` that the oracle restores in a liquid-only world (`solver/`, no `dynamics/`).

`summary` reads $SYNTHETIC_OUT/cases/<case>/ and the trials, and writes summary.json,
summary.md and results.csv (one row per case and reward key). A case passes when:

- every stage finished, and the two sides agree exactly (`4dcodebench-compare --atol 0`);
- the world Harbor scored is the reference world (as above);
- on both sides, both gates are open and no reading is `error`, and Harbor's `executable` is 1;
- the verifier restored the reference world's empty `dynamics/` exactly when the published
  world is liquid-only;
- no memory-cgroup OOM kill was logged during either scoring run, when the kernel log was readable;
- on the control case (B_01), every applicable metric is 1.0, as in the 100-case run.

One documented exception (adapter README, Changes relative to upstream): on G_02, upstream's
`interpenetration` worker pool is OOM-killed at 64 GiB (and at 88 GiB). An `error` on exactly
that key on both sides, with memory-cgroup OOM kills, is reported as a known exception and
does not fail the case; every other check still applies.

Peak memory is the largest `docker stats` reading of any container while each side scored.
Exit status 1 when any case did not pass, or a check could not be made.
"""

from __future__ import annotations

import argparse
import csv
import filecmp
import json
import re
import sys
from pathlib import Path

ADAPTER = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ADAPTER / "src"))

from harbor_4dcodebench.rewards import REWARD_KEYS  # noqa: E402

STAGES = ("fetch", "integrity", "task", "original", "harbor", "world", "compare")
MEMORY_CASES = ("G_02", "S_02")  # a scorer worker was OOM-killed under the old 32 GiB limit
CONTROL_ALL_ONE = ("B_01",)      # every applicable metric 1.0 in the 100-case run
# documented exceptions: case -> reward keys that may be `error` on both sides, OOM kills allowed
KNOWN_EXCEPTIONS = {"G_02": ("interpenetration",)}
UNITS = {"b": 1, "kib": 2**10, "mib": 2**20, "gib": 2**30, "tib": 2**40,
         "kb": 10**3, "mb": 10**6, "gb": 10**9, "tb": 10**12}


# -- world -----------------------------------------------------------------------------

def liquid_only(world: Path) -> bool:
    """The adapter's liquid_only_world: a liquid in solver/ and no dynamics/."""
    return (world / "solver").is_dir() and not (world / "dynamics").exists()


def tree(root: Path) -> tuple[set[str], set[str]]:
    dirs, files = set(), set()
    for path in root.rglob("*"):
        (dirs if path.is_dir() else files).add(path.relative_to(root).as_posix())
    return dirs, files


def compare_worlds(reference: Path, submitted: Path) -> dict:
    ref_dirs, ref_files = tree(reference)
    sub_dirs, sub_files = tree(submitted)
    problems = []
    restored = False
    extra_dirs = sub_dirs - ref_dirs
    if "dynamics" in extra_dirs and liquid_only(reference) and not any((submitted / "dynamics").iterdir()):
        restored = True
        extra_dirs.discard("dynamics")
    for name in sorted(extra_dirs):
        problems.append(f"directory only in the submitted world: {name}")
    for name in sorted(ref_dirs - sub_dirs):
        problems.append(f"directory missing from the submitted world: {name}")
    for name in sorted(sub_files - ref_files):
        problems.append(f"file only in the submitted world: {name}")
    for name in sorted(ref_files - sub_files):
        problems.append(f"file missing from the submitted world: {name}")
    size = 0
    for name in sorted(ref_files & sub_files):
        size += (reference / name).stat().st_size
        if not filecmp.cmp(reference / name, submitted / name, shallow=False):
            problems.append(f"file differs: {name}")
    return {"identical": not problems, "restored_empty_dynamics": restored, "files": len(ref_files),
            "bytes": size, "problems": problems[:50]}


def world_main(args: argparse.Namespace) -> int:
    result = compare_worlds(args.reference, args.submitted)
    if args.json:
        args.json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if result["problems"]:
        print("DIFFERENT: " + "; ".join(result["problems"][:5]))
        return 1
    print("identical" + (" except the restored empty dynamics/" if result["restored_empty_dynamics"] else "")
          + f" ({result['files']} files, {result['bytes']} bytes)")
    return 0


# -- memory and OOM --------------------------------------------------------------------

def parse_size(text: str) -> float | None:
    match = re.fullmatch(r"\s*([0-9.]+)\s*([A-Za-z]+)\s*", text)
    if not match or match.group(2).lower() not in UNITS:
        return None
    return float(match.group(1)) * UNITS[match.group(2).lower()]


def peak_memory(tsv: Path) -> dict | None:
    """The largest reading in a `<time>\\t<container>\\t<used> / <limit>` sample file."""
    if not tsv.is_file():
        return None
    best = None
    for line in tsv.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split("\t")
        if len(parts) != 3 or "/" not in parts[2]:
            continue
        used, limit = (parse_size(x) for x in parts[2].split("/", 1))
        if used is not None and (best is None or used > best["used_bytes"]):
            best = {"container": parts[1], "used_bytes": used, "limit_bytes": limit}
    if best is None:
        return None
    best["used_gib"] = round(best["used_bytes"] / 2**30, 2)
    best["limit_gib"] = round(best["limit_bytes"] / 2**30, 2) if best["limit_bytes"] else None
    return best


def oom_kills(path: Path) -> int | None:
    """New memory-cgroup OOM kills between `before N` and `after M`; None if unreadable."""
    if not path.is_file():
        return None
    counts = dict(line.split(None, 1) for line in path.read_text(encoding="utf-8").splitlines() if " " in line)
    try:
        return int(counts["after"]) - int(counts["before"])
    except (KeyError, ValueError):
        return None


# -- summary ---------------------------------------------------------------------------

def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def marker(case_dir: Path, stage: str) -> str | None:
    path = case_dir / f"{stage}.ok"
    return path.read_text(encoding="utf-8").strip() if path.is_file() else None


def side_checks(name: str, reward: dict | None, detail: dict | None,
                allowed: tuple[str, ...] = ()) -> tuple[list[str], list[str]]:
    """(problems, the allowed keys that are `error`) for one side."""
    if reward is None or detail is None:
        return [f"{name}: no results/reward.json or reward.detail.json"], []
    problems = []
    for gate in ("video_gate", "world_gate"):
        if not (detail.get(gate) or {}).get("ok"):
            problems.append(f"{name}: {gate} closed ({detail.get('gate_failure')})")
    errors = sorted(key for key in REWARD_KEYS if reward.get(key) == "error")
    unexpected = [key for key in errors if key not in allowed]
    if unexpected:
        problems.append(f"{name}: error on {', '.join(unexpected)}")
    return problems, [key for key in errors if key in allowed]


def summarize_case(out: Path, data_home: Path, case: str) -> dict:
    C = out / "cases" / case
    row: dict = {"case": case, "problems": [], "warnings": [], "known_exception": []}
    problems, warnings, known = row["problems"], row["warnings"], row["known_exception"]
    allowed = KNOWN_EXCEPTIONS.get(case, ())
    reference = data_home / "data" / "synthetic" / case / "world"
    row["liquid_only"] = liquid_only(reference) if reference.is_dir() else None
    row["group"] = ("liquid-only" if row["liquid_only"] else "memory" if case in MEMORY_CASES
                    else "control" if case in CONTROL_ALL_ONE else "other")
    failed = sorted(p.stem for p in C.glob("*.failed"))
    for stage in STAGES:
        if marker(C, stage) is None:
            problems.append(f"stage {stage} not done" + (f" (failed: {(C / f'{stage}.failed').read_text().strip()})"
                                                         if stage in failed else ""))
    if row["liquid_only"] is None:
        problems.append(f"no reference world at {reference}")

    original = C / (marker(C, "original") or "-")
    harbor = C / (marker(C, "harbor") or "-")
    trial = out / "trials" / ((harbor / "trial").read_text().strip() if (harbor / "trial").is_file() else "-")
    o_results = original / "results"
    o_reward, o_detail = read_json(o_results / "reward.json"), read_json(o_results / "reward.detail.json")
    results = trial / "verifier" / "4dcodebench" / "results"
    h_reward, h_detail = read_json(results / "reward.json"), read_json(results / "reward.detail.json")
    o_problems, o_expected = side_checks("original", o_reward, o_detail, allowed)
    h_problems, h_expected = side_checks("harbor", h_reward, h_detail, allowed)
    problems += o_problems + h_problems
    if o_expected != h_expected:
        problems.append(f"known-exception keys differ: original error on {o_expected}, harbor on {h_expected}")
    elif o_expected:
        known.append(f"error on {', '.join(o_expected)} on both sides (documented OOM exception)")

    rewards = read_json(trial / "verifier" / "reward.json") or {}
    row["executable"] = rewards.get("executable")
    if row["executable"] != 1:
        problems.append(f"harbor executable = {row['executable']}")
    result = read_json(trial / "result.json") or {}
    if result.get("exception_info"):
        problems.append("harbor trial exception: " + json.dumps(result["exception_info"])[:300])
    readings = read_json(trial / "verifier" / "4dcodebench_readings.json") or {}
    row["reference_dynamics_restored"] = readings.get("reference_empty_dynamics_restored")
    if row["liquid_only"] is not None and row["reference_dynamics_restored"] is not row["liquid_only"]:
        problems.append(f"verifier restored the reference dynamics/: {row['reference_dynamics_restored']}, "
                        f"expected {row['liquid_only']}")

    world = read_json(C / "world.json")
    row["world"] = None if world is None else ("identical, empty dynamics/ restored"
                                               if world["restored_empty_dynamics"] else "identical")
    if world is None or world["problems"]:
        problems.append("submitted world: " + ("not checked" if world is None else "; ".join(world["problems"][:3])))
    elif world["restored_empty_dynamics"] is not bool(row["liquid_only"]):
        problems.append("submitted world: restored dynamics/ does not match the reference being liquid-only")

    compare = read_json(C / "compare.json")
    exit_file = C / "compare.exit"
    row["compare_exit"] = int(exit_file.read_text().strip()) if exit_file.is_file() else None
    if compare is None or row["compare_exit"] != 0 or compare.get("problems"):
        problems.append("comparison: " + ("; ".join((compare or {}).get("problems", [])[:5])
                                          or f"exit {row['compare_exit']}"))
    row["max_abs_diff"] = max((r["abs_diff"] for r in (compare or {}).get("rows", []) if r.get("abs_diff") is not None),
                              default=None)

    if case in CONTROL_ALL_ONE and h_reward:
        below = sorted(k for k in REWARD_KEYS if isinstance(h_reward.get(k), (int, float)) and h_reward[k] != 1.0)
        if below:
            problems.append(f"control case below 1.0 on {', '.join(below)}")

    for side, directory in (("original", original), ("harbor", harbor)):
        row[f"{side}_runtime_sec"] = (read_json(directory / f"timing-{side}.json") or {}).get("runtime_sec")
        row[f"{side}_peak_memory"] = peak_memory(directory / f"memory-{side}.tsv")
        kills = oom_kills(directory / f"oom-{side}.txt")
        row[f"{side}_oom_kills"] = kills
        if kills is None:
            warnings.append(f"{side}: kernel log not readable, OOM kills not counted")
        elif kills > 0 and known:
            known.append(f"{side}: {kills} memory-cgroup OOM kill(s) during scoring")
        elif kills > 0:
            problems.append(f"{side}: {kills} memory-cgroup OOM kill(s) during scoring")
        if row[f"{side}_peak_memory"] is None:
            warnings.append(f"{side}: no memory samples")
    row["readings"] = {key: {"original": (o_reward or {}).get(key), "harbor": (h_reward or {}).get(key),
                             "reward": rewards.get(key)} for key in REWARD_KEYS}
    row["passed"] = not problems
    return row


def gib(peak: dict | None) -> str:
    return "-" if peak is None else f"{peak['used_gib']:.1f} / {peak['limit_gib']}"


def write_markdown(out: Path, rows: list[dict], memory_mb: int | None) -> None:
    passed = sum(r["passed"] for r in rows)
    excepted = sum(bool(r["passed"] and r["known_exception"]) for r in rows)
    note = f"; {excepted} with a documented known exception" if excepted else ""
    lines = [
        "# Synthetic rerun: original scorer vs Harbor oracle",
        "",
        f"Scorer memory limit: {memory_mb} MiB on both sides. Exact comparison (`--atol 0`).",
        "",
        f"**overall: {'PASSED' if passed == len(rows) else 'NOT PASSED'}** ({passed}/{len(rows)} cases{note})",
        "",
        ("| case | group | passed | executable | world | reference dynamics/ restored | max diff "
         "| original s | harbor s | peak GiB original (used / limit) | peak GiB Harbor | OOM kills (orig/harbor) |"),
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['case']} | {r['group']} "
            f"| {('yes (known exception)' if r['known_exception'] else 'yes') if r['passed'] else '**NO**'} "
            f"| {r['executable']} | {r['world']} "
            f"| {r['reference_dynamics_restored']} | {r['max_abs_diff']} | {r['original_runtime_sec']} "
            f"| {r['harbor_runtime_sec']} | {gib(r['original_peak_memory'])} | {gib(r['harbor_peak_memory'])} "
            f"| {r['original_oom_kills']}/{r['harbor_oom_kills']} |")
    for r in rows:
        if r["problems"] or r["warnings"] or r["known_exception"]:
            lines += ["", f"## {r['case']}", *[f"- problem: {p}" for p in r["problems"]],
                      *[f"- known exception: {k}" for k in r["known_exception"]],
                      *[f"- warning: {w}" for w in r["warnings"]]]
    lines += ["", "## Readings (identical on both sides unless a problem is listed above)", "",
              "| metric | " + " | ".join(r["case"] for r in rows) + " |",
              "|---|" + "---|" * len(rows)]
    for key in REWARD_KEYS:
        cells = []
        for r in rows:
            value = r["readings"][key]["harbor"]
            cells.append(f"{value:.6g}" if isinstance(value, (int, float)) else str(value))
        lines.append(f"| {key} | " + " | ".join(cells) + " |")
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def summary_main(args: argparse.Namespace) -> int:
    rows = [summarize_case(args.out, args.data_home, case) for case in args.cases.split()]
    (args.out / "summary.json").write_text(json.dumps({"memory_mb": args.memory_mb, "cases": rows}, indent=2) + "\n",
                                           encoding="utf-8")
    with (args.out / "results.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["case", "key", "original", "harbor", "harbor_reward"])
        for r in rows:
            for key in REWARD_KEYS:
                reading = r["readings"][key]
                writer.writerow([r["case"], key, reading["original"], reading["harbor"], reading["reward"]])
    write_markdown(args.out, rows, args.memory_mb)
    return 0 if rows and all(r["passed"] for r in rows) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    world = sub.add_parser("world", help="compare a submitted world with the reference world")
    world.add_argument("--reference", type=Path, required=True)
    world.add_argument("--submitted", type=Path, required=True)
    world.add_argument("--json", type=Path)
    summary = sub.add_parser("summary", help="summarize the rerun")
    summary.add_argument("--out", type=Path, required=True, help="$SYNTHETIC_OUT")
    summary.add_argument("--data-home", type=Path, required=True, help="$SYNTHETIC_HOME")
    summary.add_argument("--cases", required=True, help="space-separated case names, e.g. 'B_09 G_02'")
    summary.add_argument("--memory-mb", type=int, default=None)
    args = parser.parse_args(argv)
    return world_main(args) if args.command == "world" else summary_main(args)


if __name__ == "__main__":
    sys.exit(main())
