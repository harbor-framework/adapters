"""Run and reconcile bounded, restartable model-free Harbor controls."""

from hashlib import sha256
from importlib.metadata import version
from itertools import batched, count
import json
from pathlib import Path
import subprocess
import sys

from harbor.models.job.lock import TrialLock
from harbor.models.trial.result import TrialResult
from harbor.publisher.packager import Packager

from .adapter import ANSWER_PATH, LETTERS, read_source, write_json


CASES = (*LETTERS, "oracle", "empty", "multiple")
REPLAY_AGENT = "mmlu-answer-replay"


def load(path):
    return json.loads(path.read_bytes())


def load_tasks(build_dir, source, task_ids):
    path = build_dir / "manifest.json"
    manifest = load(path)
    if manifest["adapter"] != "mmlu" or manifest["harbor_version"] != version("harbor"):
        raise ValueError("Use the matching MMLU build and Harbor version")
    if source is not None and read_source(source)[0] != manifest["source"]["files"]:
        raise ValueError("Source files differ from the build manifest")
    tasks = {task["task_name"]: task for task in manifest["tasks"]}
    if task_ids is not None:
        tasks = {name: tasks[name] for name in dict.fromkeys(task_ids)}
    if not tasks:
        raise ValueError("No tasks selected")
    for name, task in tasks.items():
        if task["registry_name"] != f"mmlu/{name}" or Path(name).name != name:
            raise ValueError(f"Unexpected task name: {name}")
        actual, _ = Packager.compute_content_hash(build_dir / "tasks" / name)
        if f"sha256:{actual}" != task["task_digest"]:
            raise ValueError(f"Task differs from manifest: {name}")
    return tasks, sha256(path.read_bytes()).hexdigest()


def control(task_path, row, case):
    raw_gold = (task_path / "tests/gold.txt").read_bytes()
    gold = raw_gold.decode().removesuffix("\n")
    if gold not in tuple(LETTERS) or raw_gold != (gold + "\n").encode():
        raise ValueError(f"Invalid gold letter for {task_path.name}")
    answer = {"oracle": gold + "\n", "empty": "", "multiple": "A C\n"}.get(case, case + "\n")
    return row | {"path": task_path, "answer": answer, "reward": int(case in {"oracle", gold})}


def read_artifact(trial_dir):
    items = load(trial_dir / "artifacts/manifest.json")
    match, = [item for item in items if item["source"] == ANSWER_PATH and item["status"] == "ok"
              and item["type"] == "file"]
    local = trial_dir / match["destination"]
    if local.is_symlink() or not local.resolve().is_relative_to((trial_dir / "artifacts").resolve()):
        raise ValueError(f"Unexpected collected submission: {trial_dir.name}")
    return local.read_bytes()


def check_native(path, trial, row, provider, agent):
    phases = (trial.environment_setup, trial.agent_setup, trial.agent_execution, trial.verifier)
    lock = TrialLock.model_validate_json((path / "lock.json").read_bytes())
    if (trial.exception_info or not trial.finished_at or any(
            not phase or not phase.started_at or not phase.finished_at or phase.finished_at < phase.started_at
            for phase in phases)):
        raise ValueError(f"Trial did not finish cleanly: {trial.trial_name}")
    if (trial.task_checksum != row["harbor_checksum"] or lock.task.digest != row["task_digest"]
            or trial.verifier_environment_mode != "separate" or trial.agent_info.name != agent
            or trial.agent_info.model_info is not None or trial.config.environment.type != provider):
        raise ValueError(f"Unexpected native trial configuration: {trial.trial_name}")


def reconcile(path, trial, row, provider, case):
    agent = "oracle" if case == "oracle" else REPLAY_AGENT
    check_native(path.parent, trial, row, provider, agent)
    data = read_artifact(path.parent)
    digest = sha256(data).hexdigest()
    verifier = path.parent / "verifier"
    wanted = {"status": "read", "bytes_read": len(data), "sha256": digest}
    reward = row["reward"]
    if (data != row["answer"].encode() or load(verifier / "answer-evidence.json") != wanted
            or trial.verifier_result.rewards != {"reward": reward}
            or (verifier / "reward.txt").read_text().strip() != str(reward)):
        raise ValueError(f"Submission, verifier or reward mismatch: {case}/{trial.task_name}")
    return {"case": case, "task": row["task_name"], "task_digest": row["task_digest"],
            "harbor_checksum": trial.task_checksum, "submission_sha256": digest,
            "trial_sha256": sha256(path.read_bytes()).hexdigest(), "trial_id": str(trial.id), "reward": reward}


def collect(job_dir, planned, provider, case):
    pending = {row["registry_name"]: row for row in planned}
    records = []
    for path in sorted(job_dir.glob("*/result.json")):
        trial = TrialResult.model_validate_json(path.read_bytes())
        row = pending.pop(trial.task_name, None)
        if row is None:
            raise ValueError(f"Unexpected trial: {trial.task_name}")
        records.append(reconcile(path, trial, row, provider, case))
    if pending:
        raise ValueError(f"Incomplete native coverage in {job_dir.name}: {len(pending)} tasks remain")
    return sorted(records, key=lambda row: row["task"])


def launch(work, job_name, planned, provider, concurrency, case):
    config = {
        "job_name": job_name, "jobs_dir": str(work / "jobs"), "n_attempts": 1,
        "n_concurrent_trials": concurrency, "retry": {"max_retries": 0},
        "environment": {"type": provider}, "tasks": [{"path": str(row["path"])} for row in planned],
        "agents": [{"name": "oracle"}],
    }
    if case != "oracle":
        replay = work / f"{job_name}-replay.json"
        write_json(replay, {row["files"]["instruction.md"]: row["answer"] for row in planned})
        config["agents"] = [{"import_path": f"{__package__}.replay:AnswerReplayAgent",
                             "kwargs": {"answers_path": str(replay)}}]
    config_path = work / f"{job_name}.json"
    write_json(config_path, config)
    command = [str(Path(sys.executable).with_name("harbor")), "run", "--config", str(config_path)]
    with (work / f"{job_name}.log").open("x") as log:
        subprocess.run(command, check=True, timeout=1800, stdout=log, stderr=subprocess.STDOUT)


def run_shard(work, name, planned, provider, concurrency, case):
    receipt = work / f"{name}-receipt.json"
    if receipt.is_file():
        previous = load(receipt)
        records = collect(work / "jobs" / previous["job"], planned, provider, case)
        if previous["trials"] != records:
            raise ValueError(f"Previously recorded native evidence changed: {name}")
        return records
    job = next(f"{name}-a{attempt}" for attempt in count() if not (work / f"{name}-a{attempt}.log").exists())
    launch(work, job, planned, provider, concurrency, case)
    records = collect(work / "jobs" / job, planned, provider, case)
    write_json(receipt, {"job": job, "trials": records})
    print(f"{job}: {len(records)} scored controls", flush=True)
    return records


def run(source, build_dir, work, *, provider, concurrency, cases=CASES, shard_size=64, task_ids=None):
    tasks, digest = load_tasks(build_dir, source, task_ids)
    settings = {"manifest_sha256": digest, "provider": provider, "concurrency": concurrency,
                "cases": list(cases), "shard_size": shard_size, "task_ids": list(tasks)}
    work.mkdir(parents=True, exist_ok=True)
    plan = work / "plan.json"
    if plan.exists() and load(plan) != settings:
        raise ValueError("Resume with the same acceptance inputs or use a fresh work directory")
    write_json(plan, settings)
    results = []
    for case in cases:
        selected = tasks if case not in {"empty", "multiple"} else [next(iter(tasks))]
        for index, names in enumerate(batched(selected, shard_size)):
            planned = [control(build_dir / "tasks" / name, tasks[name], case) for name in names]
            results.extend(run_shard(work, f"{case}-{index:04d}", planned, provider, concurrency, case))
    summary = settings | {"harbor_version": version("harbor"), "trials": results}
    write_json(work / "acceptance.json", summary)
    return summary
