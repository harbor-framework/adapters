#!/usr/bin/env python3
"""Check one generated real-world 4DCodeBench task: structure, configuration and data isolation.

    python scripts/real_pilot/check_task.py --task <datasets/4dcodebench/real-...> \\
        --upstream <4DCodeBench checkout> --data-home <dir with cases/, data/, SHA256SUMS> [--json out.json]

Standard library only (plus this adapter's own package, imported from src/). Checks:

    layout        task.toml, instruction.md, environment/, tests/, solution/ and nothing else
    task.toml     the task name, the two artifacts, a separate no-network verifier with
                  8 CPUs, SCORER_MEMORY_MB and 1 GPU, kind/case/oracle metadata, the agent timeout;
                  no unrendered template placeholder in any text file of the task
    instruction   instruction.md is byte-identical to environment/task/TASK.md, and the
                  whole environment/task/ is what the adapter renders from the checkout
                  (render_agent_context), file for file
    agent side    environment/ holds only Dockerfile, docker-compose.yaml, task/ and
                  input/reference.mp4; the video is the case's (SHA256SUMS); the Dockerfile
                  copies only task/ and input/reference.mp4
    leakage       no file of the agent side (or instruction.md) has the content of any
                  private file of the case (annotation, estimates), and no agent-side path
                  names one
    verifier side tests/ holds the six verifier files and bench/ with exactly the case's
                  video, annotation and seven estimates, each matching SHA256SUMS;
                  rewards.py, run_verifier.py and test.sh are this adapter's; case.json
                  lists the real required data
    solution      only solve.sh, the explicit UNRESOLVED oracle (exit status 1)

Prints a JSON report; exit status 1 when any check fails.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
import tomllib
from pathlib import Path

ADAPTER = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ADAPTER / "src"))

from harbor_4dcodebench.adapter import (  # noqa: E402
    AGENT_TIMEOUT_SEC,
    DEFAULT_AGENT_IMAGE,
    DEFAULT_SCORER_IMAGE,
    METRIC_SCRIPT,
    REQUIRED_DATA,
    SCORER_MEMORY_MB,
    REWARDS_MODULE,
    TEMPLATE_DIR,
    UPSTREAM_COMMIT,
    render_agent_context,
    task_id_for,
)

# the task files the adapter renders from a template with `{name}` placeholders
RENDERED = ("task.toml", "environment/Dockerfile", "tests/Dockerfile", "solution/solve.sh")
VERIFIER_FILES = {"Dockerfile", "docker-compose.yaml", "test.sh", "run_verifier.py", "rewards.py", "case.json"}
# a placeholder the adapter's template renderer would have replaced: {name}
UNRENDERED = re.compile(r"(?<!\{)\{[a-z_]+\}(?!\})")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()} if root.is_dir() else set()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--task", type=Path, required=True)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--data-home", type=Path, required=True)
    parser.add_argument("--agent-image", default=DEFAULT_AGENT_IMAGE)
    parser.add_argument("--scorer-image", default=DEFAULT_SCORER_IMAGE)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    task, home = args.task.resolve(), args.data_home.resolve()
    problems: list[str] = []
    report: dict = {"task": str(task)}

    def check(condition: bool, message: str) -> None:
        if not condition:
            problems.append(message)

    # layout and task.toml
    check({p.name for p in task.iterdir()} == {"task.toml", "instruction.md", "environment", "tests", "solution"},
          f"layout: top level is {sorted(p.name for p in task.iterdir())}")
    config = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
    meta = config.get("metadata", {})
    kind, case = meta.get("kind"), meta.get("case", "")
    name = case.partition("/")[2]
    report["case"] = case
    check(kind == "real" and case.startswith("real/") and name, f"task.toml: metadata kind/case {kind!r}/{case!r}")
    check(config["task"]["name"] == f"4dcodebench/{task_id_for('real', name)}" and task.name == task_id_for("real", name),
          f"task.toml: name {config['task']['name']!r} for directory {task.name!r}")
    check(meta.get("oracle") == "unresolved", f"task.toml: oracle {meta.get('oracle')!r}")
    check(meta.get("upstream_commit") == UPSTREAM_COMMIT, f"task.toml: upstream_commit {meta.get('upstream_commit')!r}")
    check([a.get("source") for a in config.get("artifacts", [])] == ["/workspace/world", "/workspace/solution"],
          f"task.toml: artifacts {config.get('artifacts')}")
    verifier = config.get("verifier", {})
    env = verifier.get("environment", {})
    check(verifier.get("environment_mode") == "separate", "task.toml: verifier.environment_mode is not separate")
    check((env.get("network_mode"), env.get("cpus"), env.get("memory_mb"), env.get("gpus")) == ("no-network", 8, SCORER_MEMORY_MB, 1),
          f"task.toml: verifier environment {env}")
    check(config.get("environment", {}).get("gpus") == 1, "task.toml: environment.gpus is not 1")
    check(config.get("agent", {}).get("timeout_sec") == AGENT_TIMEOUT_SEC, "task.toml: agent.timeout_sec")
    report["agent_network"] = config.get("agent", {}).get("network_mode", "public (upstream default)")
    for rel in RENDERED:
        found = UNRENDERED.findall((task / rel).read_text(encoding="utf-8"))
        check(not found, f"template: {rel} has unrendered {found[:3]}")
    for rel in ("instruction.md", "environment/task/TASK.md"):
        check("{{" not in (task / rel).read_text(encoding="utf-8"), f"template: {rel} has an unrendered {{{{...}}}}")

    # the checksums fetch_case.py recorded from the Hub
    sums = {}
    for line in (home / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, path = line.split("  ", 1)
        sums[path] = digest
    video_key = f"cases/{case}/reference.mp4"
    private = {f"data/{case}/{entry}" for entry in REQUIRED_DATA["real"]}
    check(video_key in sums and private <= set(sums), "SHA256SUMS: the case's files are not all listed")
    private_digests = {sums[key] for key in private if key in sums}

    # instruction and the agent context
    environment = task / "environment"
    instruction = (task / "instruction.md").read_bytes()
    check(instruction == (environment / "task/TASK.md").read_bytes(), "instruction.md differs from environment/task/TASK.md")
    with tempfile.TemporaryDirectory() as tmp:
        render_agent_context(args.upstream.resolve(), Path(tmp) / "task")
        expected = {rel: sha256(Path(tmp) / "task" / rel) for rel in files(Path(tmp) / "task")}
    got = {rel: sha256(environment / "task" / rel) for rel in files(environment / "task")}
    check(got == expected, f"environment/task differs from the rendered agent context: "
                           f"{sorted(set(got) ^ set(expected)) or sorted(k for k in got if got[k] != expected.get(k))}")
    report["agent_context_files"] = sorted(got)

    # agent side
    agent_files = files(environment)
    allowed = {"Dockerfile", "docker-compose.yaml", "input/reference.mp4"} | {f"task/{rel}" for rel in expected}
    check(agent_files == allowed, f"agent side: unexpected {sorted(agent_files - allowed)}, missing {sorted(allowed - agent_files)}")
    check(sha256(environment / "input/reference.mp4") == sums.get(video_key), "agent side: reference.mp4 is not the case's video")
    dockerfile = (environment / "Dockerfile").read_text(encoding="utf-8")
    copies = [line.strip() for line in dockerfile.splitlines() if line.strip().startswith(("COPY", "ADD"))]
    check(copies == ["COPY task/ /task/", "COPY input/reference.mp4 /input/reference.mp4"], f"agent Dockerfile copies {copies}")
    check(f"FROM {args.agent_image}" in dockerfile, f"agent Dockerfile is not FROM {args.agent_image}")
    report["agent_side_files"] = sorted(agent_files)

    # leakage: no private content or name on the agent side
    leaked = sorted(rel for rel in agent_files if sha256(environment / rel) in private_digests)
    leaked += ["instruction.md"] if hashlib.sha256(instruction).hexdigest() in private_digests else []
    check(not leaked, f"leakage: private content on the agent side: {leaked}")
    named = sorted(rel for rel in agent_files if re.search(r"annotation|estimates|dynamic_mask|bench/", rel))
    check(not named, f"leakage: private names on the agent side: {named}")
    instructions = "\n".join(line for line in dockerfile.splitlines() if not line.lstrip().startswith("#"))
    check(not re.search(r"bench|annotation|estimates", instructions), "leakage: agent Dockerfile names private data")

    # verifier side
    tests = task / "tests"
    test_files = files(tests)
    bench = {rel for rel in test_files if rel.startswith("bench/")}
    want_bench = {f"bench/{video_key}"} | {f"bench/{key}" for key in private}
    check(test_files - bench == VERIFIER_FILES, f"verifier side: files {sorted(test_files - bench)}")
    check(bench == want_bench, f"verifier side: bench unexpected {sorted(bench - want_bench)}, missing {sorted(want_bench - bench)}")
    for rel in sorted(bench & want_bench):
        check(sha256(tests / rel) == sums.get(rel.removeprefix("bench/")), f"verifier side: {rel} differs from SHA256SUMS")
    check((tests / "rewards.py").read_bytes() == REWARDS_MODULE.read_bytes(), "verifier side: rewards.py is not the adapter's")
    for rel in ("run_verifier.py", "test.sh"):
        check((tests / rel).read_text(encoding="utf-8") == (TEMPLATE_DIR / "tests" / rel).read_text(encoding="utf-8"),
              f"verifier side: {rel} is not the template's")
    case_json = json.loads((tests / "case.json").read_text(encoding="utf-8"))
    check(case_json.get("case") == case and case_json.get("kind") == "real"
          and case_json.get("required_data") == list(REQUIRED_DATA["real"]), f"verifier side: case.json {case_json}")
    check(f"FROM {args.scorer_image}" in (tests / "Dockerfile").read_text(encoding="utf-8"),
          f"verifier Dockerfile is not FROM {args.scorer_image}")
    report["verifier_bench_files"] = sorted(bench)

    # solution
    check(files(task / "solution") == {"solve.sh"}, f"solution: files {sorted(files(task / 'solution'))}")
    solve = (task / "solution/solve.sh").read_text(encoding="utf-8")
    check("UNRESOLVED" in solve and solve.rstrip().endswith("exit 1"), "solution: solve.sh is not the unresolved oracle")

    metric = task.parent / "metric.py"
    if metric.is_file():
        check(metric.read_bytes() == METRIC_SCRIPT.read_bytes(), "dataset: metric.py is not the adapter's")
    report["problems"] = problems
    report["passed"] = not problems
    text = json.dumps(report, indent=2)
    if args.json:
        args.json.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
