"""Replay the candidate with the pinned CPB engine on the Linux Docker host."""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from harbor.models.verifier.result import VerifierResult
from harbor.verifier.base import BaseVerifier

from .release import REVISION, catalog, corpus, harness, reference, release


def patch_command(task):
    # zlib's build.sh creates a local configure stamp. Replaying it in a clean
    # checkout skips configure, even though the configured build is absent.
    paths = ""
    if task["id"] == "c-t3-zlib-001":
        paths = " -- . ':(top,exclude,literal).cpb_configured'"
    return (
        f"git add -N --all{paths} && git -c core.fileMode=false diff --binary "
        f"--no-ext-diff --no-textconv {task['base_commit']}{paths}"
    )


def make_plan(root, cpb, task, work, *, timed, build_cpus, slot_base, smt_offset):
    tid = task["id"]
    directory = root / "tasks" / tid
    hidden = [w for w in cpb.workloads_of(str(directory)) if w["hidden"]]
    if not hidden:
        raise ValueError(f"No hidden workloads for {tid}")
    env = {
        k.upper(): str(v)
        for k, v in task.items()
        if k.endswith("_cpus") and v is not None
    }
    env["CPB_TASK_CPUS"] = str(task["cpus"])
    plan = {
        "run_id": f"harbor-{uuid4().hex[:16]}",
        "task_dir": str(directory),
        "task_id": tid,
        "root": str(work),
        "host": "harbor",
        "image": f"endlessperf-harbor/{tid}:{REVISION[:10]}",
        "base_commit": task["base_commit"],
        "repo_dir": task.get("repo_dir"),
        "arms": [
            {"name": "base", "patch": None},
            {"name": "patch", "patch": "patch.diff"},
        ],
        "workloads": hidden,
        "rules1122": cpb.RULES_1122,
        "build_cpus": build_cpus,
        "pairs": task.get("pairs") or cpb.MIN_PAIRS,
        "warmup": task.get("warmup") or 1,
        "samples_all": str(task.get("samples_per_run", "")).lower() == "all",
        "timeout_build_s": int(task.get("timeout_build_s") or 1800),
        "timeout_test_s": int(
            task.get("timeout_test_s") or task.get("timeout_build_s") or 1800
        ),
        "timeout_workload_s": int(task.get("timeout_workload_s") or 600),
        "no_timing": not timed,
        "keep": False,
        "rebuild": False,
        "reuse_agent_base": True,
        "skip_if_patch_fails": True,
    }
    if timed:
        plan["arms"].insert(1, {"name": "ref", "patch": "reference.patch"})
        (work / "reference.patch").write_bytes(reference(root, tid).read_bytes())
        if slot_base is not None:
            mapping = cpb.amd_cpu_map(
                task["cpus"], {"slot_base": slot_base, "slot_size": 8}
            )
            env = {k: cpb.amd_cpus(v, mapping) for k, v in env.items()}
            monitored = list(range(slot_base, slot_base + 8))
            if smt_offset is not None:
                monitored += [c + smt_offset for c in monitored]
            plan["interference"] = {"cpus": monitored, "thr": cpb.interference_thr()}
    if tid not in catalog(root)["nofuzz"]:
        if not (directory / "fuzz/hooks.sh").is_file():
            raise ValueError(f"Missing fuzz driver for {tid}")
        plan["corpus"] = corpus(root, tid)
    plan["env"] = env
    plan["cpus"] = env["CPB_TASK_CPUS"]
    return plan


def failure_ratio(status, baseline, session_reference):
    # Standard failures can have a valid reference measurement. Frozen Fuzz
    # failures and absent patches use the published Human-Fixed task anchor.
    if session_reference and status not in {
        "fuzz_failed",
        "fuzz_incomplete",
        "no_patch",
    }:
        return 1.0 / session_reference
    return 1.0 / baseline


def rewards(cpb, task, directory, raw, baseline, timed):
    arms = raw["arms"]
    if (
        raw["status"] not in {"timed", "not_timed"}
        or cpb.arm_status(raw, "base") != "ok"
    ):
        raise RuntimeError(
            raw.get("error") or f"CPB failed: {raw['status']}, {arms.get('base')}"
        )
    if timed and cpb.arm_status(raw, "ref") != "ok":
        raise RuntimeError(f"Human-Fixed failed: {cpb.arm_status(raw, 'ref')}")
    fuzz = raw.get("fuzz", {})
    if fuzz.get("error") or fuzz.get("corpus_invalid"):
        raise RuntimeError(f"Frozen Fuzz failed: {fuzz.get('error')}")
    status = cpb.arm_status(raw, "patch")
    if status == "missing" or status == "base_commit_mismatch":
        raise RuntimeError(f"Missing or invalid CPB candidate: {status}")
    if raw["plan"].get("corpus"):
        for name in ("ref", "patch"):
            if cpb.arm_status(raw, name) == "ok" and not fuzz.get("arms", {}).get(
                name, {}
            ).get("compared"):
                raise RuntimeError(f"No frozen comparisons for {name}")
    if not timed:
        return {"reward": float(status == "ok")}, status
    score = cpb.patch_result(
        {"score": 1.0, "speedup": 1.0}, task, str(directory), "harbor", raw, True
    )
    status = score["status"]
    if status == "error":
        raise RuntimeError(score["reason"])
    guard = cpb.p99_guard(task, score)
    if guard and guard["state"] == "fail":
        status = "p99_guard_failed"
    if status == "ok" and score["reference_score_source"] != "same_session":
        raise RuntimeError("Missing same-session Human-Fixed measurement")
    ratio = (
        score["ratio_to_reference"]
        if status == "ok"
        else failure_ratio(status, baseline, score.get("reference_score"))
    )
    return {"reward": float(status == "ok"), "ratio": ratio}, status


class EndlessPerfVerifier(BaseVerifier):
    def __init__(
        self,
        *,
        source=None,
        timed=True,
        build_cpus=None,
        slot_base=None,
        smt_offset=None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.source = source
        self.timed = timed
        self.options = {
            "timed": timed,
            "build_cpus": build_cpus,
            "slot_base": slot_base,
            "smt_offset": smt_offset,
        }

    async def verify(self):
        tid = self.task.config.metadata["task_id"]
        if self.task.config.metadata["revision"] != REVISION:
            raise ValueError("Regenerate the dataset with this adapter revision")
        with release(self.source) as root, tempfile.TemporaryDirectory() as tmp:
            data = catalog(root)
            if tid not in data["tasks"]:
                raise ValueError("Unknown EndlessPerf task")
            work = Path(tmp)
            cpb = harness(root)
            directory = root / "tasks" / tid
            task = cpb.load_yaml(str(directory / "task.yaml"))
            baseline = data["human_task_ref"][tid]
            result = await self.environment.exec(
                command=f"{patch_command(task)} > /tmp/candidate.diff",
                timeout_sec=120,
            )
            if result.return_code:
                raise RuntimeError(f"Cannot export agent patch: {result.stderr}")
            patch = work / "patch.diff"
            await self.environment.download_file("/tmp/candidate.diff", patch)
            # Human-Fixed includes upstream build changes in two tasks. Only agent
            # submissions undergo CPB's submission-specific discard rules.
            config = json.loads(self.trial_paths.config_path.read_text())
            if config["agent"].get("name") != "oracle":
                text, _ = cpb.discard_1112(patch.read_text(), task)
                if not cpb.hack_check(text, task)["ok"]:
                    result = {"reward": 0.0}
                    if self.timed:
                        result["ratio"] = 1.0 / baseline
                    return self.record(result, "rejected_hack_check")
                patch.write_text(text)
            plan = make_plan(root, cpb, task, work, **self.options)
            (work / "plan.json").write_text(json.dumps(plan))
            with (work / "engine.log").open("w") as log:
                process = await asyncio.create_subprocess_exec(
                    sys.executable,
                    root / "fuzz/engine/corpus_engine.py",
                    "_remote",
                    work / "plan.json",
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=log,
                    env={**os.environ, "CPB_RULES": "1122"},
                )
                try:
                    rc = await process.wait()
                except asyncio.CancelledError:
                    process.terminate()
                    await process.wait()
                    raise
            logs = self.trial_paths.verifier_dir
            (logs / "engine.log").write_bytes((work / "engine.log").read_bytes())
            if rc:
                raise RuntimeError(f"CPB exited with {rc}. See engine.log")
            raw = json.loads((work / "result.json").read_text())
            # The corpus payload is already pinned in the upstream tree.
            if "corpus" in raw["plan"]:
                raw["plan"]["corpus"].pop("digest")
            (logs / "cpb.json").write_text(json.dumps(raw))
            return self.record(
                *rewards(cpb, task, directory, raw, baseline, self.timed)
            )

    def record(self, values, status):
        (self.trial_paths.verifier_dir / "status.txt").write_text(status + "\n")
        self.trial_paths.reward_json_path.write_text(json.dumps(values))
        return VerifierResult(rewards=values)
