#!/usr/bin/env python3
"""Score RSI-Exam parity runs and check the adapter contract's overlap criterion.

    score_parity.py ~/work/jobs/parity/full          # expects <side>/<run>/<job>/<trial>/result.json

Per-run score = mean hidden-set reward over the selected tasks. Genuine agent failures
(including agent timeouts) keep whatever the verifier scored; trials with no verifier
reward count as 0 and are listed separately as infrastructure failures, never silently
dropped or retried. Mean and *sample* SEM are computed from the raw run arrays.
"""

from __future__ import annotations

import glob
import json
import math
import os
import statistics as st
import sys

# Exceptions that mean the harness, not the agent, failed (verifier never produced a
# trustworthy reward). Agent-side outcomes (e.g. AgentTimeoutError) are genuine results.
# Names as raised by Harbor 0.27.0. ApiError (model API failure, e.g. rate limiting) is
# counted as infrastructure so it is surfaced for diagnosis rather than read as a score.
INFRA_EXCEPTIONS = {
    "AddTestsDirError",
    "AgentSetupTimeoutError",
    "ApiError",
    "UnknownApiError",
    "DownloadVerifierDirError",
    "EnvironmentStartTimeoutError",
    "HealthcheckError",
    "ImageMirrorError",
    "ImageRegistryUnavailableError",
    "RewardFileEmptyError",
    "RewardFileNotFoundError",
    "SandboxBuildFailedError",
    "TransferError",
    "VerifierOutputParseError",
    "VerifierTimeoutError",
}


def load_run(run_dir: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for path in glob.glob(os.path.join(run_dir, "*", "*", "result.json")):
        r = json.load(open(path))
        task = os.path.basename(r["config"]["task"]["path"])
        rewards = (r.get("verifier_result") or {}).get("rewards") or {}
        exc = (r.get("exception_info") or {}).get("exception_type") or ""
        out[task] = {"reward": rewards.get("reward"), "exception": exc, "trial": os.path.dirname(path)}
    return out


def sem(xs: list[float]) -> float:
    return st.stdev(xs) / math.sqrt(len(xs)) if len(xs) >= 2 else float("nan")


def main(root: str) -> None:
    sides = {}
    for side in ("original", "harbor"):
        runs = {}
        for run_dir in sorted(glob.glob(os.path.join(root, side, "*"))):
            if os.path.isdir(run_dir):
                runs[os.path.basename(run_dir)] = load_run(run_dir)
        sides[side] = runs

    tasks = sorted({t for runs in sides.values() for run in runs.values() for t in run})
    if not tasks:
        sys.exit(f"no results under {root}")

    summary = {}
    for side, runs in sides.items():
        scores, infra = [], []
        for name, run in runs.items():
            vals = []
            for t in tasks:
                rec = run.get(t)
                if rec is None:
                    infra.append((name, t, "missing"))
                    vals.append(0.0)
                    continue
                if rec["reward"] is None:
                    infra.append((name, t, rec["exception"] or "no reward"))
                    vals.append(0.0)
                    continue
                if rec["exception"] in INFRA_EXCEPTIONS:
                    infra.append((name, t, rec["exception"]))
                vals.append(float(rec["reward"]))
            scores.append(sum(vals) / len(tasks))
        summary[side] = {"runs": dict(zip(runs, scores)), "scores": scores, "infra": infra}
        m = st.mean(scores) if scores else float("nan")
        print(f"{side:9s} runs={[round(s, 4) for s in scores]}  mean={m:.4f} ± {sem(scores):.4f} (sample SEM)")
        for run, t, why in infra:
            print(f"   infra/no-reward: run={run} task={t} ({why})")

    o, h = summary["original"]["scores"], summary["harbor"]["scores"]
    if o and h:
        overlap = max(o) >= min(h) and max(h) >= min(o)
        print(f"\nrange overlap (ADP-PARITY): {'MATCH' if overlap else 'NO MATCH'}  "
              f"original=[{min(o):.4f}, {max(o):.4f}] harbor=[{min(h):.4f}, {max(h):.4f}]")
        if len(o) < 2 or len(h) < 2:
            print("note: fewer than 2 runs on a side; SEM undefined, parity not yet claimable")

    print("\nper-task mean reward (original | harbor):")
    for t in tasks:
        cols = []
        for side in ("original", "harbor"):
            v = [r[t]["reward"] for r in sides[side].values() if t in r and r[t]["reward"] is not None]
            cols.append(f"{st.mean(v):.3f} (n={len(v)})" if v else "   —   ")
        print(f"  {t:54s} {cols[0]:>14s} | {cols[1]:>14s}")

    fmt = lambda xs: f"{st.mean(xs):.4f} ± {sem(xs):.4f}" if len(xs) >= 2 else None
    print("\nparity_experiment.json metric entry:")
    print(json.dumps({
        "benchmark_name": "RSI-Exam", "metric": "mean normalized hidden-set score",
        "original": fmt(o), "harbor": fmt(h),
        "original_runs": [round(x, 6) for x in o], "harbor_runs": [round(x, 6) for x in h],
    }, indent=2))


if __name__ == "__main__":
    main(os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/work/jobs/parity/full"))
