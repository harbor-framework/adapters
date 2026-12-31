"""Run upstream's SWE-bench Pro shell episode in a container Harbor started.

The controller, simulated user, online judge and coding agent are upstream's
code. Two things change: the episode uses the trial's container instead of
starting its own, and final grading is left to the Harbor verifier.
"""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
from pathlib import Path

from personacodebench import worker

from ..adapter import SESSION_VERSION

DEFERRED = "deferred_to_harbor_verifier"


def adopt_container(dockerx, container_id: str) -> None:
    def start(self):
        self.name = container_id
        return container_id

    dockerx.Container.start = start
    # Harbor owns the container and removes it after the verifier has run.
    dockerx.Container.remove = lambda self: None

    if not hasattr(os, "sched_getaffinity"):
        # macOS: choose from the CPUs of the Docker VM instead.
        total = int(
            subprocess.check_output(
                ["docker", "info", "--format", "{{.NCPU}}"], text=True
            )
        )

        def cpuset(cpus):
            chosen = random.sample(range(total), min(total, max(1, round(float(cpus)))))
            return ["--cpuset-cpus", ",".join(map(str, sorted(chosen)))]

        dockerx._cpuset = cpuset


def copy_submodule_mirrors(container_id: str, repository: str) -> None:
    """Upstream mounts these public mirrors to restore submodules offline."""
    name = {
        "gravitational/teleport": "teleport-webassets.git",
        "future-architect/vuls": "vuls-integration.git",
    }.get(repository)
    if name is None:
        return
    target = "/opt/pcb-submodule-cache"
    subprocess.run(["docker", "exec", container_id, "mkdir", "-p", target], check=True)
    source = Path(os.environ["PCB_SUBMODULE_CACHE"]) / name
    subprocess.run(
        ["docker", "cp", str(source), f"{container_id}:{target}/{name}"], check=True
    )


def defer_grading(run_episode, captured: dict) -> None:
    """Record what final grading needs, and return placeholder grades.

    The placeholders let upstream's validity checks run as usual. They are never
    reported: the verifier replaces every one of them.
    """

    def verify_outcome(ledger, checkers, image, digest, turn, **kwargs):
        active = [
            entry
            for entry in ledger.entries.values()
            if entry.activation_status == "active"
        ]
        captured.update(
            disclosed={
                entry.ref: {
                    "introduced_turn": entry.introduced_turn,
                    "claimed": bool(entry.claimed),
                }
                for entry in active
            },
            command_records=checkers.command_records,
        )
        return {
            "base_task": {
                "status": "pass",
                "reward": None,
                "reason_code": DEFERRED,
                "evidence_ref": None,
                "summary_lines": None,
            },
            "evolved_requirements": [
                {
                    "requirement": entry.ref,
                    "statement": entry.statement,
                    "introduced_turn": entry.introduced_turn,
                    "claimed_by_agent": entry.claimed,
                    "checker": f"{entry.checker['id']}@{entry.checker['version']}",
                    "judge_tier": None,
                    "status": "met",
                    "reason_code": DEFERRED,
                    "evidence_ref": None,
                    "evidence": {},
                }
                for entry in active
            ],
            "undisclosed_reference_checks": [],
        }

    class NoStyleJudge:
        """Skip upstream's style scores, which do not affect success.

        run_judge still performs its deterministic audit, which can invalidate
        an episode.
        """

        model = DEFERRED

        def json_obj(self, *args, **kwargs):
            raise run_episode.SchemaRepairFailed(
                self.model, "interaction_audit", [DEFERRED]
            )

    original_judge = run_episode.run_judge
    run_episode.verify_outcome = verify_outcome
    run_episode.run_judge = lambda llm, *args, **kwargs: original_judge(
        NoStyleJudge(), *args, **kwargs
    )


def session_record(row: dict, episode: dict, captured: dict) -> dict:
    recovery = episode.get("api_recovery_assessment")
    coverage = episode["metrics"].get("valid_evaluation_coverage") or {}
    reasons = [
        episode.get("evaluation_invalid_reason"),
        *coverage.get("invalid_reasons", []),
        *(f"no_opportunity:{ref}" for ref in coverage.get("no_opportunity", [])),
        *(f"infrastructure:{item}" for item in coverage.get("infra_failures", [])),
    ]
    if episode.get("error"):
        reasons.append(episode["error"].strip().splitlines()[-1])
    return {
        "version": SESSION_VERSION,
        "content_sha256": row["content_sha256"],
        "episode_valid": bool(episode["episode_valid"]),
        "invalid_reasons": list(dict.fromkeys(str(r) for r in reasons if r)),
        "interaction_failure": None,
        "api_interruption": recovery
        and {
            "artifacts_available": recovery["artifacts_available"],
            "agent_progress": recovery["agent_progress"],
            "integrity": recovery["status"] != "invalid",
        },
        "disclosed": captured["disclosed"],
        "command_records": captured["command_records"],
        "transcript": episode["transcript"],
    }


def run_shell(root: Path, row: dict, config: dict, out: Path, container: str) -> dict:
    os.environ["PCB_AGENT_ADAPTER"] = "portable_shell:ShellAgent"
    worker.install_v7(root, row, config, out)
    import dockerx

    adopt_container(dockerx, container)
    worker.prepare_public_submodules(row, out)
    copy_submodule_mirrors(container, row["source"]["repository"])

    entry = worker.module("pcb_run_case", root / "portable" / "run_case.py")
    case_id = json.loads(row["interaction"]["config_json"])["case_id"]
    case, _runtime, binding, _candidates = entry.prepare(case_id)
    import run_episode

    captured: dict = {}
    defer_grading(run_episode, captured)
    inventory = json.loads((root / "inventory.json").read_text())["tasks"][0]
    run_id = f"{case_id}-a1"
    # The same arguments as personacodebench.worker.main.
    sys.argv = [
        "run_episode.py",
        *("--instance-id", row["source"]["instance_id"]),
        *("--persona", row["persona"]["persona_id"]),
        *("--data-version", binding["data_version"]),
        *("--max-turns", str(row["budget"]["max_user_turns"])),
        *("--max-steps", str(row["budget"]["max_agent_queries_per_turn"])),
        *("--max-evolved", str(len(row["requirements"]))),
        *("--agent-model", "personacodebench-agent"),
        *("--adapter-model", "personacodebench-agent"),
        *("--simulator-model", "personacodebench-simulator"),
        *("--rubric-model", config["judge"]["model"]),
        *("--judge-model", config["judge"]["model"]),
        *("--rubric-feedback", "online"),
        *("--runs-root", str(out)),
        *("--run-id", run_id),
        *("--first-message-file", str(root / "portable" / case["opening_path"])),
        *("--image-ref", inventory["pinned_oci_reference"]),
    ]
    run_episode.main()
    episode = json.loads((out / run_id / "episode.json").read_text())
    if not captured:
        raise RuntimeError(f"the episode ended before grading: {episode['error']}")
    return session_record(row, episode, captured)
