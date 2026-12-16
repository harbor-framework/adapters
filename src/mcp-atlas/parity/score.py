"""Grade both sides of the MCP Atlas parity experiment with the same upstream scorer and judge.

Usage: python score.py RUN_DIR PHASE [PHASE ...]
  RUN_DIR holds tasks/, jobs/upstream/<phase>/<task>.json and jobs/harbor/<phase>/.
  PHASE "smoke" prints mean coverage per side; other phases are paired runs and are
  aggregated into scores.json with mean ± sample SEM, run-score overlap, and per-task MSE.

Requires score_claims.py (upstream scorer) on PYTHONPATH and EVAL_LLM_MODEL,
EVAL_LLM_BASE_URL, EVAL_LLM_API_KEY for the judge.
"""

import asyncio
import json
import os
import statistics
import sys
from pathlib import Path

from score_claims import AsyncLiteLLMClient, CoverageEvaluator, EvaluatorConfig, extract_claims

METRICS = (
    ("claim_coverage", lambda score: score),
    ("pass_0_50", lambda score: score >= 0.50),
    ("pass_0_75", lambda score: score >= 0.75),
)


def harbor_answer(root, phase, task_id):
    files = list((root / "jobs/harbor" / phase).glob(f"{task_id}__*/agent/answer.txt"))
    if len(files) != 1:
        raise RuntimeError(f"Expected one Harbor answer for {phase}/{task_id}, found {len(files)}.")
    return files[0].read_text()


async def grade_phase(root, phase, evaluator):
    subset = "smoke" if phase == "smoke" else "full"
    task_ids = sorted(path.name for path in (root / "tasks" / subset).iterdir() if path.is_dir())
    scores = {"upstream": {}, "harbor": {}}
    for task_id in task_ids:
        claims = extract_claims(json.loads((root / "tasks" / subset / task_id / "tests/claims.json").read_text()))
        if not claims:
            raise ValueError(f"No usable reference claims for {task_id}.")
        answers = {
            "upstream": json.loads((root / "jobs/upstream" / phase / f"{task_id}.json").read_text())["response"],
            "harbor": harbor_answer(root, phase, task_id),
        }
        for side, answer in answers.items():
            if not answer.strip():
                result = {"coverage_score": 0.0, "explanation": "No submitted answer"}
            else:
                result = await evaluator.evaluate(claims, answer.strip())
                if any(row["reason"].startswith("Evaluation failed:") for row in result["per_claim"]):
                    raise RuntimeError(f"Judge did not grade every claim for {side}/{phase}/{task_id}.")
            scores[side][task_id] = result["coverage_score"]
            out = root / "grades" / phase / side / f"{task_id}.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(result) + "\n")
    return scores


def sem(values):
    return statistics.stdev(values) / len(values) ** 0.5


async def main():
    root, phases = Path(sys.argv[1]), sys.argv[2:]
    config = EvaluatorConfig(model_name=os.environ["EVAL_LLM_MODEL"], semaphore_limit=1)
    evaluator = CoverageEvaluator(AsyncLiteLLMClient(config), config)
    runs = {}
    for phase in phases:
        scores = await grade_phase(root, phase, evaluator)
        if phase == "smoke":
            for side, values in scores.items():
                print(f"Smoke {side} mean claim coverage: {statistics.mean(values.values()):.4f}")
        else:
            runs[phase] = scores
    if not runs:
        return
    summary = {"runs": runs, "metrics": {}}
    for metric, transform in METRICS:
        per_side = {
            side: [100 * statistics.mean(transform(s) for s in run[side].values()) for run in runs.values()]
            for side in ("upstream", "harbor")
        }
        entry = {"original_runs": per_side["upstream"], "harbor_runs": per_side["harbor"]}
        if len(runs) >= 2:
            entry["original"] = f"{statistics.mean(per_side['upstream']):.2f} ± {sem(per_side['upstream']):.2f}"
            entry["harbor"] = f"{statistics.mean(per_side['harbor']):.2f} ± {sem(per_side['harbor']):.2f}"
        low = max(min(per_side["upstream"]), min(per_side["harbor"]))
        entry["ranges_overlap"] = low <= min(max(per_side["upstream"]), max(per_side["harbor"]))
        task_ids = next(iter(runs.values()))["harbor"]
        entry["per_task_mse"] = statistics.mean(
            (statistics.mean(transform(run["upstream"][t]) for run in runs.values())
             - statistics.mean(transform(run["harbor"][t]) for run in runs.values())) ** 2
            for t in task_ids
        )
        summary["metrics"][metric] = entry
        print(f"{metric}: original {entry.get('original', per_side['upstream'])} | "
              f"harbor {entry.get('harbor', per_side['harbor'])} | overlap {entry['ranges_overlap']} | "
              f"MSE {entry['per_task_mse']:.4f}")
    (root / "scores.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
