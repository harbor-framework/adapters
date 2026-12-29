"""Cross-check a completed single-agent Harbor job with the original CLI.

Run with the pinned upstream uv project (see README). Use the submitted
artifacts, original manifest, grader and scorer. No model calls are made.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import tomllib
from pathlib import Path

from common.verification_budget import VerificationPolicy
from evaluator.modes import proof_from_scratch
from evaluator.proof_module_result import MODULE_RESULT_PREFIX, parse_module_result_json
from evaluator.runner import _parse_grader_result
from evaluator.score import proof_unit_score

UPSTREAM = Path(proof_from_scratch.__file__).resolve().parents[3]
ENVIRONMENT = (
    Path(__file__).resolve().parents[1] / "src/tlaps_bench/task-template/environment"
)
CATALOG = "proof-library-catalog.json"


def saved_trust(logs, metadata):
    """Re-derive Harbor trust from its checker output before starting a replay."""
    lines = (logs / "check.result").read_text().splitlines()
    raw = [
        line.removeprefix(MODULE_RESULT_PREFIX)
        for line in lines
        if line.startswith(MODULE_RESULT_PREFIX)
    ]
    saved = logs / "module_result.json"
    # A timeout in SANY can precede the first module record.
    if (
        not raw
        and not saved.exists()
        and any(line.startswith("CHECK-TIMEOUT:") for line in lines)
    ):
        return []
    if len(raw) != 1:
        raise ValueError("Expected exactly one module result")
    ids = tuple(metadata["proof_unit_ids"])
    parsed = parse_module_result_json(raw[0], ids)
    if parsed != json.loads(saved.read_bytes()):
        raise ValueError("Stored module result differs from checker output")
    policy = VerificationPolicy.create(metadata["base_check_timeout_sec"], ids)
    if parsed["verification"]["policy"] != policy.as_dict():
        raise ValueError("Stored checker policy differs from the task policy")
    return parsed["trusted_proof_unit_ids"]


def replay(mode, image, catalog, metadata, candidate, output):
    spec = metadata["spec_id"]
    target = Path(mode.benchmark_dir()) / spec
    ids = mode.module_task_spec(str(target)).proof_unit_ids
    policy = VerificationPolicy.create(metadata["base_check_timeout_sec"], ids)
    if policy.effective_timeout_secs != metadata["effective_check_timeout_sec"]:
        raise ValueError(f"Incorrect upstream budget for {spec}")
    output.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        benchmark = Path(tmp) / "benchmark"
        work = Path(tmp) / "agent"
        benchmark.mkdir()
        for item in [target, *map(Path, mode.get_dependencies(str(target)))]:
            shutil.copyfile(item, benchmark / item.name)
        (benchmark / CATALOG).write_bytes(catalog)
        shutil.copytree(benchmark, work)
        shutil.copyfile(candidate, work / target.name)
        command = mode.checker_command(
            "/workspace",
            target.name,
            "/results/check.result",
            policy.effective_timeout_secs,
            benchmark_dir="/benchmark",
        )
        start = time.monotonic()
        run = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                "--cpus",
                str(policy.cpus),
                "--memory",
                "96g",
                "-v",
                f"{UPSTREAM}/src:/upstream/src:ro",
                "-v",
                f"{benchmark}:/benchmark:ro",
                "-v",
                f"{work}:/workspace",
                "-v",
                f"{output.resolve()}:/results",
                "-e",
                "PYTHONPATH=/upstream/src",
                "-e",
                "PYTHONDONTWRITEBYTECODE=1",
                "-e",
                "HOME=/tmp",
                "-e",
                f"TLAPS_CHECK_TIMEOUT={policy.effective_timeout_secs}",
                "-e",
                f"TLAPS_VERIFICATION_POLICY={json.dumps(policy.as_dict())}",
                image,
                "python3",
                "-m",
                "tlaps_bench.cli",
                "check",
                *command[1:],
                "--check-cpus",
                str(policy.cpus),
                "--no-git-track",
            ],
            capture_output=True,
            text=True,
        )
        result = dict(
            benchmark=spec,
            mode=mode.name,
            proof_unit_ids=list(ids),
            module=target.stem,
            backend="replay",
            grading_time_secs=time.monotonic() - start,
            sha256=hashlib.sha256(candidate.read_bytes()).hexdigest(),
        )
        (output / "stdout.txt").write_text(run.stdout)
        (output / "stderr.txt").write_text(run.stderr)
        _parse_grader_result(
            run.returncode, run.stdout, result, expected_module_unit_ids=ids
        )
        (output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--job-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    revision = subprocess.check_output(
        ["git", "-C", UPSTREAM, "rev-parse", "HEAD"], text=True
    ).strip()
    subprocess.run(
        ["git", "-C", UPSTREAM, "diff", "--quiet", "HEAD", "--", "src", "benchmark"],
        check=True,
    )
    tasks = {
        p.parent.name: tomllib.loads(p.read_text())["metadata"]
        for p in args.tasks.glob("*/task.toml")
    }
    summary = json.loads((args.job_dir / "result.json").read_bytes())
    if not summary.get("finished_at") or summary["n_total_trials"] != len(tasks):
        parser.error("Expected a finished job with one trial per generated task")
    if summary["stats"].get("n_retries", 0):
        parser.error("Use a job without retried trials for a matched replay")
    trials = {}
    harbor_ids = {}
    agent = None
    for path in args.job_dir.glob("*/result.json"):
        result = json.loads(path.read_bytes())
        task = result["task_name"].split("/")[-1]
        if task not in tasks or task in trials or result["exception_info"] is not None:
            parser.error(f"Unexpected, duplicate or failed trial: {path}")
        agent = agent or result["agent_info"]
        if result["agent_info"] != agent:
            parser.error(f"Mixed agents or models: {path}")
        rewards = (result.get("verifier_result") or {}).get("rewards")
        reward_path = path.parent / "verifier/reward.json"
        if (
            not result.get("reward_valid", True)
            or not rewards
            or not reward_path.is_file()
            or rewards != json.loads(reward_path.read_bytes())
        ):
            parser.error(f"Invalid or inconsistent Harbor reward: {path}")
        try:
            logs = reward_path.parent
            if float((logs / "reward.txt").read_text()) != rewards["reward"]:
                raise ValueError("Text reward differs from JSON reward")
            harbor_ids[task] = saved_trust(logs, tasks[task])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            parser.error(f"Invalid Harbor evidence in {logs}: {exc}")
        trials[task] = path.parent
    if not tasks or tasks.keys() != trials.keys():
        parser.error("Expected exactly one completed trial for each generated task")
    if any(meta["source_revision"] != revision for meta in tasks.values()):
        parser.error(f"Checkout {revision} differs from the generated tasks")
    args.output_dir.mkdir(parents=True)
    image = (
        subprocess.check_output(
            ["docker", "build", "-q", "--target", "tools", ENVIRONMENT], text=True
        )
        .strip()
        .splitlines()[-1]
    )
    catalog = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            image,
            "cat",
            f"/opt/proof-libraries/{CATALOG}",
        ]
    )
    mode = proof_from_scratch.ProofFromScratch(str(UPSTREAM / "benchmark"), "check")
    results = []
    mismatches = []
    harbor_trusted = harbor_total = 0
    for slug, trial in sorted(trials.items()):
        spec = tasks[slug]["spec_id"]
        candidate = trial / "artifacts/workspace" / Path(spec).name
        if candidate.is_symlink() or not candidate.is_file():
            parser.error(f"Missing or invalid submission: {candidate}")
        report = replay(
            mode, image, catalog, tasks[slug], candidate, args.output_dir / slug
        )
        results.append(report)
        reward = json.loads((trial / "verifier/reward.json").read_bytes())
        harbor_trusted += reward["trusted_proof_units"]
        harbor_total += reward["proof_units"]
        trusted = report.get("trusted_proof_unit_ids", [])
        if (
            report["check_verdict"] == "ERROR"
            or report["proof_unit_ids"] != tasks[slug]["proof_unit_ids"]
            or trusted != harbor_ids[slug]
            or len(trusted) != reward["trusted_proof_units"]
            or len(report["proof_unit_ids"]) != reward["proof_units"]
            or len(trusted) / reward["proof_units"] != reward["reward"]
            or int(len(trusted) == reward["proof_units"]) != reward["module_complete"]
        ):
            mismatches.append(slug)
        print(
            slug,
            report["check_verdict"],
            len(trusted),
            "/",
            reward["proof_units"],
            flush=True,
        )
    (args.output_dir / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    score = proof_unit_score(results)
    print(score)
    if mismatches:
        raise SystemExit(f"Disagreements: {', '.join(mismatches)}")
    if score.excluded_modules or (
        score.trusted_units,
        score.total_units,
        score.represented_modules,
    ) != (harbor_trusted, harbor_total, len(tasks)):
        raise SystemExit("The upstream scorer and Harbor counts disagree")


if __name__ == "__main__":
    main()
