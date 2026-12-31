"""Run upstream's staged DeepSWE episode in a container Harbor started.

The coding agent works in the trial's container. Public tests and probes keep
using upstream's own clean containers. The final review and the official tests
are left to the Harbor verifier.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

from personacodebench import deepswe

from ..adapter import SESSION_VERSION

DEFERRED = "deferred_to_harbor_verifier"


class GradingDeferred(Exception):
    """Stops upstream's final review, which the Harbor verifier repeats."""


def run_deepswe(root: Path, row: dict, config: dict, out: Path, container: str) -> dict:
    task_id = row["source"]["task_id"]
    persona_id = row["persona"]["persona_id"]
    project = out / "project"
    shutil.copytree(root / "project", project)
    # Upstream's clean containers use an image built from the same Dockerfile.
    image = deepswe.prepare_image(row, root, out)
    (project / "environment-images.json").write_text(json.dumps({task_id: image}))
    sessions = out / "environments"
    sessions.mkdir()
    os.environ.update(
        DS_TASK_ID=task_id,
        DS_PERSONA_ID=persona_id,
        DS_PROTOCOL="staged",
        DS_RUNTIME="harbor",
        DS_CODING_BACKEND="json_act",
        DS_HARBOR_WORK_ROOT=str(sessions),
    )
    deepswe.configure_roles(config)
    sys.path.insert(0, str(project))
    os.chdir(project)
    from dspilot import delivery_runtime

    # Upstream freezes the plan in a process of its own.
    pipeline = "harbor"
    pair = {
        "task_id": task_id,
        "persona_id": persona_id,
        "delivery_id": f"{task_id}--{persona_id}",
    }
    prepared = delivery_runtime.command(
        project,
        pair,
        "harbor",
        "preflight",
        arguments=[
            *("--pipeline-id", pipeline, "--arm", "pivot"),
            *("--opening-directory", str(project / "frozen-opening")),
        ],
    )
    os.environ["DS_STAGED_PLAN_PATH"] = prepared["plan"]

    from dspilot import recovery_staged, run_staged
    from dspilot.api import Client
    from dspilot.sandbox import Box

    class AdoptedBox(Box):
        """The coding agent's box: the container that Harbor owns."""

        def __init__(self, **kwargs) -> None:
            self.name = container

        def close(self) -> None:
            pass

    def client(log: Path, **kwargs):
        if log.name.startswith("final-review"):
            raise GradingDeferred(DEFERRED)
        return Client(log, **kwargs)

    def official(patch: str, directory: Path, *, official: bool) -> dict:
        return {"status": DEFERRED, "reward": None}

    result = run_staged.episode(
        pipeline,
        "pivot",
        client,
        box_factory=AdoptedBox,
        official_evaluator=official,
    )
    run = project / "runs" / pipeline
    if not (run / "final-snapshot.json").is_file():
        raise RuntimeError(f"the episode left no snapshot: {result['error']}")
    stage = result["stage"]
    authorization = run_staged.environment(stage["implementation_authorized"])
    if run_staged.BINDING_SPEC.raw["staged"].get("recovery_fixture"):
        authorization += " " + recovery_staged.permission(stage["last_stage"])
    return session_record(row, result, run, authorization)


def session_record(row: dict, result: dict, run: Path, authorization: str) -> dict:
    def read(name: str):
        return json.loads((run / name).read_text())

    stage, turns, snapshot = (
        result["stage"],
        read("turns.json"),
        read("final-snapshot.json"),
    )
    turn_of = {turn["event_id"]: turn["turn"] for turn in turns}
    checks = read("checks.json")
    invalid = [
        str(reason)
        for reason in (
            result["error"],
            result["original_exclusion_reason"],
            result["persona_evaluation_exclusion"],
        )
        if reason
    ]
    interruption = None
    if result["api_recovery_assessment"]:
        recovery = result["api_recovery_assessment"]
        interruption = {
            "artifacts_available": recovery["artifacts_available"],
            "agent_progress": recovery["agent_progress"],
            "integrity": not (
                stage["environment_violations"]
                or result["original_exclusion_reason"]
                or result["persona_evaluation_exclusion"]
            ),
        }
    exhausted = result["coding_time_budget_exhausted"] or (
        interruption and result["api_recovery_assessment"]["budget_exhausted"]
    )
    return {
        "version": SESSION_VERSION,
        "content_sha256": row["content_sha256"],
        "episode_valid": not invalid,
        "invalid_reasons": invalid,
        "interaction_failure": "coding_time_budget_exhausted" if exhausted else None,
        "api_interruption": interruption,
        "disclosed": {
            key: turn_of[event]
            for key, event in read("requirement-disclosures.json")["events"].items()
        },
        "command_records": [],
        "transcript": turns,
        "evidence": {
            "initial": read("initial-snapshot.json"),
            "snapshot": snapshot,
            "records": read("actions.json"),
            "validations": [
                json.loads(path.read_text())
                for path in sorted(run.glob("public-[0-9]*/result.json"))
            ],
            "frozen": read("early-evidence.json"),
            "observed_change": read("observed-change.json"),
            "permanent": {key: checks[key] for key in stage["permanent_violations"]},
            "violations": stage["environment_violations"],
            "stage": stage["last_stage"],
            "implementation_authorized": stage["implementation_authorized"],
            "authorization": authorization,
        },
        "patch": snapshot["patch"],
    }
