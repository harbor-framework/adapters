#!/usr/bin/env python3
"""Score RSI-Exam parity runs and check the adapter contract's overlap criterion.

    score_parity.py ~/work/jobs/parity/full          # expects <side>/<run>/<job>/<trial>/result.json
    score_parity.py ~/work/jobs/parity/full --recovery ~/work/jobs/parity/rerun

Per-run score = mean hidden-set reward over the run's *valid* trials. Genuine agent
outcomes keep whatever the verifier scored: agent timeouts, the per-trial spend cap
(NonZeroAgentExitCodeError) and any other scored agent failure all count. A trial is
*excluded* from its run mean (not counted as 0) when the harness or model provider,
not the agent, failed: its exception type is in INFRA_EXCEPTIONS (even if the verifier
still produced a number), it has no verifier reward, or the task has no result at all.
Excluded trials are listed with their trial directory, each run's valid count is
printed, and any run with exclusions is flagged INCOMPLETE before the overlap verdict.
Nothing is silently dropped or retried. Mean and *sample* SEM are computed from the
per-run scores.

Recovery (--recovery DIR, layout <side>/<run>[-<suffix>]/<job>/<trial>/result.json):
a re-run of an excluded slot, with the same configuration, fills that slot whatever it
scores. A recovery result never replaces a valid trial, and a recovery that itself
fails for an infrastructure reason leaves the slot excluded. Each original attempt
stays on disk and is listed next to its recovery.
"""

from __future__ import annotations

import glob
import json
import math
import os
import statistics as st
import sys

# Exceptions that mean the harness or the model provider, not the agent, failed, so the
# verifier's number (if any) is not a trustworthy measurement of the agent. Names as
# raised by Harbor 0.27.0 (harbor/agents/installed/base.py and the trial/verifier
# errors). Deliberately NOT here: AgentTimeoutError, plain NonZeroAgentExitCodeError
# (how the per-trial spend cap ends a run), OutputTokenExceededError,
# ContextWindowExceededError and AgentSafetyRefusalError; those are agent outcomes.
INFRA_EXCEPTIONS = {
    # harness / environment / verifier
    "AddTestsDirError",
    "AgentSetupTimeoutError",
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
    # model provider / API transport
    "ApiError",
    "ApiConnectionClosedError",
    "ApiInternalServerError",
    "ApiOverloadedError",
    "ApiProviderResourceNotFoundError",
    "ApiRateLimitError",
    "ApiResponseStalledError",
    "ApiUsageLimitError",
    "UnknownApiError",
    "AgentAuthenticationError",
    "ModelNotFoundError",
    "NetworkConnectionError",
}


def load_run(run_dir: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for path in sorted(glob.glob(os.path.join(run_dir, "*", "*", "result.json"))):
        r = json.load(open(path))
        task = os.path.basename(r["config"]["task"]["path"])
        rewards = (r.get("verifier_result") or {}).get("rewards") or {}
        exc = (r.get("exception_info") or {}).get("exception_type") or ""
        if task in out:
            print(f"WARNING: {run_dir}: more than one result for {task}; using {path}")
        out[task] = {"reward": rewards.get("reward"), "exception": exc, "trial": os.path.dirname(path)}
    return out


def is_valid(rec: dict | None) -> bool:
    return rec is not None and rec["exception"] not in INFRA_EXCEPTIONS and rec["reward"] is not None


def apply_recovery(sides: dict, rec_root: str) -> list[tuple]:
    log = []
    for side, runs in sides.items():
        for rdir in sorted(glob.glob(os.path.join(rec_root, side, "*"))):
            if not os.path.isdir(rdir):
                continue
            run = os.path.basename(rdir).split("-")[0]
            if run not in runs:
                sys.exit(f"recovery {rdir}: no run {run!r} on side {side}")
            for task, rec in load_run(rdir).items():
                old = runs[run].get(task)
                if is_valid(old):
                    sys.exit(f"recovery {rdir}: {task} already valid in {side}/{run}; refusing to replace")
                if is_valid(rec):
                    runs[run][task] = rec
                log.append((side, run, task, old, rec))
    return log


def sem(xs: list[float]) -> float:
    return st.stdev(xs) / math.sqrt(len(xs)) if len(xs) >= 2 else float("nan")


def main(root: str, rec_root: str | None = None) -> None:
    sides = {}
    for side in ("original", "harbor"):
        runs = {}
        for run_dir in sorted(glob.glob(os.path.join(root, side, "*"))):
            if os.path.isdir(run_dir):
                runs[os.path.basename(run_dir)] = load_run(run_dir)
        sides[side] = runs

    if rec_root:
        print(f"recovery results from {rec_root}:")
        for side, run, task, old, rec in apply_recovery(sides, rec_root):
            was = (old or {}).get("exception") or "missing result"
            now = "kept excluded" if not is_valid(rec) else f"reward={float(rec['reward']):.4f}"
            print(f"   {side}/{run} {task}: original attempt {was} "
                  f"({os.path.relpath(old['trial'], root) if old else '-'}) -> recovery {now} "
                  f"({os.path.relpath(rec['trial'], rec_root)})")
        print()

    tasks = sorted({t for runs in sides.values() for run in runs.values() for t in run})
    if not tasks:
        sys.exit(f"no results under {root}")

    summary = {}
    incomplete = []
    for side, runs in sides.items():
        scores, excluded, counts = [], [], []
        for name, run in runs.items():
            vals = []
            for t in tasks:
                rec = run.get(t)
                if rec is None:
                    excluded.append((name, t, "missing result", "-"))
                elif rec["exception"] in INFRA_EXCEPTIONS:
                    excluded.append((name, t, rec["exception"], rec["trial"]))
                elif rec["reward"] is None:
                    excluded.append((name, t, rec["exception"] or "no reward", rec["trial"]))
                else:
                    vals.append(float(rec["reward"]))
            counts.append(len(vals))
            scores.append(sum(vals) / len(vals) if vals else float("nan"))
            if len(vals) < len(tasks):
                incomplete.append((side, name, len(vals)))
        summary[side] = {"scores": scores, "counts": counts}
        m = st.mean(scores) if scores else float("nan")
        runs_txt = ", ".join(f"{n}={s:.4f} ({c}/{len(tasks)})" for n, s, c in zip(runs, scores, counts))
        print(f"{side:9s} {runs_txt}  mean={m:.4f} ± {sem(scores):.4f} (sample SEM)")
        for run, t, why, trial in excluded:
            print(f"   excluded (infra): run={run} task={t} ({why}) trial={trial}")

    o, h = summary["original"]["scores"], summary["harbor"]["scores"]
    if o and h:
        if incomplete:
            print("\nWARNING: INCOMPLETE runs: run means are over valid trials only, so these runs "
                  "cover different task sets; re-run the excluded trials before treating parity as final:")
            for side, run, n in incomplete:
                print(f"   {side}/{run}: {n}/{len(tasks)} valid")
        overlap = max(o) >= min(h) and max(h) >= min(o)
        print(f"\nrange overlap (ADP-PARITY): {'MATCH' if overlap else 'NO MATCH'}"
              f"{' (INCOMPLETE)' if incomplete else ''}  "
              f"original=[{min(o):.4f}, {max(o):.4f}] harbor=[{min(h):.4f}, {max(h):.4f}]")
        if len(o) < 2 or len(h) < 2:
            print("note: fewer than 2 runs on a side; SEM undefined, parity not yet claimable")

    print("\nper-task mean reward (original | harbor):")
    for t in tasks:
        cols = []
        for side in ("original", "harbor"):
            v = [r[t]["reward"] for r in sides[side].values()
                 if t in r and r[t]["reward"] is not None and r[t]["exception"] not in INFRA_EXCEPTIONS]
            cols.append(f"{st.mean(v):.3f} (n={len(v)})" if v else "   —   ")
        print(f"  {t:54s} {cols[0]:>14s} | {cols[1]:>14s}")

    fmt = lambda xs: f"{st.mean(xs):.4f} ± {sem(xs):.4f}" if len(xs) >= 2 else None
    print("\nparity_experiment.json metric entry:")
    print(json.dumps({
        "benchmark_name": "RSI-Exam", "metric": "mean normalized hidden-set score",
        "original": fmt(o), "harbor": fmt(h),
        "original_runs": [round(x, 6) for x in o], "harbor_runs": [round(x, 6) for x in h],
    }, indent=2))
    print("valid trials per run: original", summary["original"]["counts"],
          "harbor", summary["harbor"]["counts"], f"(of {len(tasks)})")


if __name__ == "__main__":
    args = sys.argv[1:]
    rec = None
    if "--recovery" in args:
        i = args.index("--recovery")
        rec = os.path.expanduser(args[i + 1])
        del args[i:i + 2]
    main(os.path.expanduser(args[0] if args else "~/work/jobs/parity/full"), rec)
