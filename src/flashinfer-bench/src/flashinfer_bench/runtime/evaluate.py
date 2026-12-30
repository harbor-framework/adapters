"""Run the upstream evaluator and scorer, retaining its full trace output."""

import argparse
import json
import math
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

from assets import DEFAULT_CACHE, check_gpu, prepare


class SubmissionError(ValueError):
    """Agent submission is missing, malformed, or violates the task contract."""


def score_result(result, candidate, baseline, expected):
    """Reject incomplete infrastructure runs before delegating all scoring upstream."""
    traces = result.traces[candidate.definition]
    for solution in (baseline, candidate):
        actual = [t for t in traces if t.solution == solution.name]
        if Counter(t.workload.uuid for t in actual) != Counter(expected):
            raise RuntimeError(
                f"Incomplete evaluation for {solution.name}; no score published"
            )
        if any(t.evaluation is None for t in actual):
            raise RuntimeError("Missing evaluation; no score published")
    # Baseline failures are handled by the upstream scorer: only workloads with
    # a passing baseline participate. Do not add an adapter-only all-pass gate.
    score = result.get_solution_score(candidate.name, baseline_author="baseline")
    if score is None or not math.isfinite(score.avg_speedup):
        raise RuntimeError("No finite comparable upstream score")
    return score


def load_candidate(solution_path: Path, manifest: dict, baseline, solution_cls):
    """Validate the agent's submission, raising SubmissionError on contract faults."""
    try:
        raw = solution_path.read_text(encoding="utf-8")
    except (FileNotFoundError, IsADirectoryError, UnicodeDecodeError) as exc:
        raise SubmissionError(
            f"Unreadable submission at {solution_path}: {exc}"
        ) from exc
    try:
        candidate = solution_cls.model_validate_json(raw)
    except ValueError as exc:
        raise SubmissionError(f"Invalid Solution JSON: {exc}") from exc
    if candidate.definition != manifest["definition"]:
        raise SubmissionError(
            f"Solution must target definition {manifest['definition']!r}"
        )
    if candidate.author == "baseline" or candidate.name == baseline.name:
        raise SubmissionError("Solution must not impersonate the baseline")
    return candidate


def _run_isolated_pass(
    data, root: Path, definition: str, solution, config, trace_set_cls, benchmark_cls
):
    """Evaluate one solution in its own Benchmark lifecycle so candidate code cannot
    mutate global PyTorch/CUDA/Triton state inside the baseline's persistent worker."""
    single = trace_set_cls(
        root=root,
        definitions=data.definitions,
        workloads=data.workloads,
        solutions={definition: [solution]},
        traces={},
    )
    with closing(benchmark_cls(single, config)) as bench:
        result = bench.run_all(dump_traces=False)
    return list(result.traces.get(definition, []))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--task", type=Path, default=Path("/tests"))
    p.add_argument("--solution", type=Path, default=Path("/workspace/solution.json"))
    p.add_argument("--output", type=Path, default=Path("/logs/verifier"))
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for filename in (
        "reward.txt",
        "reward.json",
        "score.json",
        "traces.jsonl",
        "eval_config.json",
        "submission_error.json",
    ):
        (args.output / filename).unlink(missing_ok=True)
    from flashinfer_bench import Benchmark, BenchmarkConfig, Solution, TraceSet

    manifest = json.loads((args.task / "manifest.json").read_text())
    baseline = Solution.model_validate_json((args.task / "baseline.json").read_text())
    # Verify host GPU and pinned task inputs before inspecting the submission so
    # infrastructure failures always fail without a reward instead of scoring 0.0.
    check_gpu(manifest["target_gpu"])
    root = args.task / "data"
    prepare(root, manifest, DEFAULT_CACHE)
    data = TraceSet.from_path(str(root))
    try:
        candidate = load_candidate(args.solution, manifest, baseline, Solution)
    except SubmissionError as exc:
        # Missing or invalid agent submissions score 0.0 so they remain in the
        # benchmark denominator instead of being dropped as unscored infra failures.
        (args.output / "submission_error.json").write_text(
            json.dumps({"error": str(exc)}, indent=2) + "\n"
        )
        (args.output / "reward.txt").write_text("0.0\n")
        print(f"Submission rejected (reward=0.0): {exc}", file=sys.stderr)
        return

    config = BenchmarkConfig.default()
    (args.output / "eval_config.json").write_text(config.model_dump_json(indent=2))

    # Run baseline first in its own closed Benchmark worker, then candidate in a
    # second pass so candidate code cannot pollute baseline timings or numerics.
    definition = candidate.definition
    baseline_traces = _run_isolated_pass(
        data, root, definition, baseline, config, TraceSet, Benchmark
    )
    candidate_traces = _run_isolated_pass(
        data, root, definition, candidate, config, TraceSet, Benchmark
    )
    combined = TraceSet(
        root=root,
        definitions=data.definitions,
        workloads=data.workloads,
        solutions={definition: [baseline, candidate]},
        traces={definition: baseline_traces + candidate_traces},
    )
    with (args.output / "traces.jsonl").open("w") as stream:
        for rows in combined.traces.values():
            for trace in rows:
                stream.write(trace.model_dump_json() + "\n")
    score = score_result(combined, candidate, baseline, manifest["workload_uuids"])
    (args.output / "score.json").write_text(score.model_dump_json(indent=2))
    # Continuous upstream speedup: deliberately not clamped or converted to pass/fail.
    (args.output / "reward.txt").write_text(str(score.avg_speedup) + "\n")


if __name__ == "__main__":
    main()
