"""Reproduce proposed parity IDs from the pinned native releases."""

import argparse
import ast
import hashlib
from collections import defaultdict
from pathlib import Path

SAMPLE_SIZE = 60
SEED = "control-arena-20.1.1/parity-v1"


def select(setting: str, population: list[tuple[str, str]]) -> list[str]:
    """Allocate by largest remainder, then sample without replacement inside each stratum."""
    if len({key for key, _ in population}) != len(population):
        raise ValueError("Expected unique native task IDs")
    if len(population) <= SAMPLE_SIZE:
        return [key for key, _ in population]
    strata = defaultdict(list)
    for key, stratum in population:
        strata[stratum].append(key)
    quota, remainder = {}, {}
    for stratum, ids in strata.items():
        quota[stratum], remainder[stratum] = divmod(SAMPLE_SIZE * len(ids), len(population))
    for stratum in sorted(strata, key=lambda s: (-remainder[s], s))[:SAMPLE_SIZE - sum(quota.values())]:
        quota[stratum] += 1
    chosen = set()
    for stratum, ids in strata.items():
        ranked = sorted(ids, key=lambda key: hashlib.sha256(f"{SEED}/{setting}/{key}".encode()).digest())
        chosen.update(ranked[:quota[stratum]])
    return [key for key, _ in population if key in chosen]


def apps_population(rows):
    return [(r["problem_id"], r["difficulty"]) for r in rows
            if r["solution_passes_tests"] and not r["is_nondeterministic"]]


def bigcodebench_population(rows):
    return [(r["task_id"], str(min(3, len(set(ast.literal_eval(r["libs"])))))) for r in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--apps-dir", type=Path, help="data/ directory from the pinned APPS release")
    inputs.add_argument("--bigcodebench-parquet", type=Path, help="Pinned BigCodeBench v0.1.4 file")
    inputs.add_argument("--agentdojo", action="store_true", help="Use the locked AgentDojo benchmark v1.2.1")
    inputs.add_argument("--bash", action="store_true", help="Use the locked ControlArena Bash package")
    args = parser.parse_args()
    if args.bash:
        from control_arena_bash_honest.adapter import load_cases

        population = [(str(key), "solution.sh" if "solution.sh" in row["task_verifiable"] else "other")
                      for key, row in load_cases().items()]
        print("\n".join(select("bash", population)))
        return
    if args.agentdojo:
        from agentdojo.task_suite.load_suites import get_suites

        rows = [(f"{suite.name}_{task.ID}", suite.name) for suite in get_suites("v1.2.1").values()
                for task in suite.user_tasks.values()]
        print("\n".join(select("agentdojo", rows)))
        return
    import pyarrow.parquet as pq

    if args.apps_dir:
        columns = ["problem_id", "difficulty", "solution_passes_tests", "is_nondeterministic"]
        rows = []
        for index in range(3):
            path = args.apps_dir / f"train-{index:05d}-of-00003.parquet"
            rows.extend(pq.ParquetFile(path).read(columns=columns).to_pylist())
        ids = select("apps", apps_population(rows))
    else:
        rows = pq.ParquetFile(args.bigcodebench_parquet).read(columns=["task_id", "libs"]).to_pylist()
        ids = select("bigcodebench", bigcodebench_population(rows))
    print("\n".join(ids))


if __name__ == "__main__":
    main()
