#!/usr/bin/env python3
"""Aggregate 3DCodeBench metrics from Harbor job directories.

Harbor's own job summary reports the mean of reward.txt (= executability).
The shape metric needs per-trial raw values, so each trial's verifier writes
/logs/verifier/metrics.json; this script turns those into the numbers the
paper reports (Table 2, coding-agent rows):

  executability     fraction of scored trials whose script ran, produced >= 1
                    mesh and rendered 4 views (a missing script counts as 0)
  cd / cd_yawmin    conditional mean Chamfer distance over tasks whose
                    generated GLB loaded (upstream `conditional_mean`);
                    penalized: failures scored as 1.5 x the worst valid CD
  siglip2           SigLIP-2 text-image similarity (mean over the 4 views),
                    conditional over tasks with all 4 renders; penalized:
                    tasks without renders count as 0
                    (upstream metrics/text_image_similarity.py)
  uni3d             Uni3D 3D-3D cosine, conditional over tasks with a value;
                    penalized: others count as 0 (upstream metrics/shape_uni3d.py)

Trials voided by an infrastructure failure (no metrics.json, or a grader error
recorded in it, for which evaluate.py writes no reward) are not agent outcomes:
they are listed and kept out of every denominator. --expected-tasks only
reports how many trials are missing altogether.

Usage:
  python aggregate_metrics.py <job_dir> [<job_dir> ...] [--expected-tasks 212]
With several job dirs (one per run), it also prints mean ± sample SEM
across runs, the format required for parity_experiment.json.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def load_job(job_dir: Path) -> tuple[list[dict], list[str]]:
    """Scored trials, and the trials voided by an infrastructure failure: no
    metrics.json (the verifier never finished) or a grader error recorded in it
    (evaluate.py writes no reward then). Voided trials are not agent outcomes,
    so they are reported but kept out of every denominator."""
    rows, voided = [], []
    for trial in sorted(p for p in job_dir.iterdir() if p.is_dir()):
        m = trial / "verifier" / "metrics.json"
        if not m.is_file():
            voided.append(f"{trial.name}: no metrics.json")
            continue
        r = json.loads(m.read_text())
        if r.get("verifier_error"):
            voided.append(f"{trial.name}: verifier_error")
            continue
        rows.append(r)
    return rows, voided


def summarize(rows: list[dict], voided: list[str], expected: int | None) -> dict:
    n = len(rows)
    if n == 0:
        return {"n_trials": 0, "n_voided": len(voided), "voided": voided}
    exec_rate = sum(int(r.get("executability") == 1) for r in rows) / n
    out = {"n_trials": n, "n_tasks": n, "n_voided": len(voided), "voided": voided,
           "n_missing": None if expected is None else max(expected - n - len(voided), 0),
           "executability": exec_rate}
    for key in ("cd", "cd_yawmin"):
        valid = [r[key] for r in rows if r.get("chamfer_status") == "OK" and r.get(key) is not None]
        out[f"{key}_n_valid"] = len(valid)
        out[f"{key}_conditional"] = sum(valid) / len(valid) if valid else None
        if valid:
            penalty = 1.5 * max(valid)
            out[f"{key}_penalized"] = (sum(valid) + penalty * (n - len(valid))) / n
        else:
            out[f"{key}_penalized"] = None

    sig = [r["siglip2_text_image"] for r in rows
           if r.get("siglip2_n_views") == 4 and r.get("siglip2_text_image") is not None]
    out["siglip2_n_valid"] = len(sig)
    out["siglip2_conditional"] = sum(sig) / len(sig) if sig else None
    out["siglip2_penalized"] = sum((r.get("siglip2_text_image") or 0.0) for r in rows) / n

    uni = [r["uni3d_3d_3d"] for r in rows
           if r.get("uni3d_status") == "OK" and r.get("uni3d_3d_3d") is not None]
    out["uni3d_n_valid"] = len(uni)
    out["uni3d_conditional"] = sum(uni) / len(uni) if uni else None
    out["uni3d_penalized"] = sum(uni) / n
    return out


def mean_sem(xs: list[float]) -> tuple[float, float | None]:
    m = sum(xs) / len(xs)
    if len(xs) < 2:
        return m, None
    return m, math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) * (len(xs) - 1)))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("job_dirs", nargs="+", type=Path)
    p.add_argument("--expected-tasks", type=int, default=None,
                   help="Tasks the job should contain; only used to report missing trials "
                        "(rates are over the scored trials)")
    p.add_argument("--json", action="store_true", help="Print machine-readable output")
    args = p.parse_args()

    per_run = {str(j): summarize(*load_job(j), args.expected_tasks) for j in args.job_dirs}
    result: dict = {"runs": per_run}
    if len(per_run) > 1:
        across = {}
        for key in ("executability", "cd_conditional", "cd_yawmin_conditional",
                    "siglip2_conditional", "uni3d_conditional"):
            vals = [r[key] for r in per_run.values() if r.get(key) is not None]
            if vals:
                m, sem = mean_sem(vals)
                across[key] = {"runs": vals, "mean": m, "sem": sem}
        result["across_runs"] = across

    if args.json:
        print(json.dumps(result, indent=2))
        return
    for job, s in per_run.items():
        print(f"{job}")
        print(f"  scored trials={s['n_trials']} voided={s['n_voided']} missing={s.get('n_missing')}")
        for v in s["voided"]:
            print(f"    voided: {v}")
        if not s["n_trials"]:
            continue
        print(f"  executability={s['executability']:.4f}")
        for key in ("cd", "cd_yawmin", "siglip2", "uni3d"):
            c, pen = s[f"{key}_conditional"], s[f"{key}_penalized"]
            print(f"  {key:<9} conditional={c if c is None else f'{c:.4f}'} "
                  f"(n={s[f'{key}_n_valid']})  penalized={pen if pen is None else f'{pen:.4f}'}")
    for key, v in result.get("across_runs", {}).items():
        sem = "n/a" if v["sem"] is None else f"{v['sem']:.4f}"
        print(f"{key}: {v['mean']:.4f} ± {sem}  runs={['%.4f' % x for x in v['runs']]}")


if __name__ == "__main__":
    main()
