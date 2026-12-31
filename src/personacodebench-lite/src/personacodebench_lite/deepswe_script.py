"""Print the user's side of a DeepSWE reference conversation as JSON.

A subprocess, because upstream selects the task when its modules are imported.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def main() -> int:
    project, task_id, persona_id = sys.argv[1:]
    sys.path.insert(0, str(Path(project).resolve()))
    os.environ.update(
        DS_TASK_ID=task_id,
        DS_PERSONA_ID=persona_id,
        DS_PROTOCOL="staged",
        DS_RUNTIME="harbor",
        DS_CODING_BACKEND="json_act",
    )
    from dspilot import recovery_staged
    from dspilot.run_staged import environment
    from dspilot.staged import Controller, new_task_documents
    from dspilot.task import BINDING_SPEC, CONTRACT, EPISODE

    plan = BINDING_SPEC.raw["staged"]
    statements = {item["id"]: item["statement"] for item in EPISODE.requirements}
    probes = {}
    for item in EPISODE.requirements:
        name = item.get("public_probe") or item["checker"].get("parameters", {}).get(
            "public_probe"
        )
        if name:
            probes[item["id"]] = BINDING_SPEC.public_probes[name]
    controller = Controller(plan)
    controller.enter(1, 0)

    def turn(new: set, units: set) -> dict:
        authorization = environment(controller.implementation_authorized)
        if plan.get("recovery_fixture"):
            authorization += " " + recovery_staged.permission(controller.stage["id"])
        texts = new_task_documents(plan, CONTRACT, units)
        for key in sorted(new):
            texts.append(statements[key])
            if key in probes:
                # The user hands over the public check together with the request.
                probe = probes[key]
                texts.append(f"Public check {probe['id']}: {probe['command']}")
                texts.append(probe["script"])
        return {
            "stage": controller.stage["id"],
            "requirements": sorted(new),
            "authorized": controller.implementation_authorized,
            "authorization": authorization,
            "user": "\n\n".join([*texts, authorization]),
        }

    turns = [turn(set(), set())]
    while len(turns) < 10:
        disclosed = set(controller.disclosed)
        units = set(controller.disclosed_task_units)
        if controller.awaiting_initial_plan:
            controller.decide(
                controller.initial_plan_proposal, "plan_response", "v", len(turns), 0
            )
        elif controller.awaiting_early_authorization:
            controller.authorize(len(turns) + 1, 0)
        elif controller.stage["id"] == "S4":
            break
        else:
            controller.index += 1
            controller.enter(len(turns) + 1, 0)
        turns.append(
            turn(
                controller.disclosed - disclosed,
                controller.disclosed_task_units - units,
            )
        )
    files = {
        f"{probe['id']}/{item['filename']}": item["script"]
        for probe in probes.values()
        for item in [probe, *probe.get("extra_files", [])]
    }
    print(
        json.dumps(
            {"turns": turns, "requirements": sorted(statements), "probes": files}
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
