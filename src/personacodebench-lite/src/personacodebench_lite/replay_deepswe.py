"""Carry out a DeepSWE reference conversation in the agent's container.

Every command is really run, and its result is recorded in the form upstream's
controller uses. Copied into ``solution/``. Standard library only.
"""

import copy
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = Path("/app")
DELIVERABLES = Path("/deliverables")
SAVED = Path("/opt/pcb-saved")


def main():
    script = json.loads((HERE / "script.json").read_text())
    os.environ.update(
        DS_TASK_ID=script["task_id"],
        DS_PERSONA_ID=script["persona_id"],
        DS_PROTOCOL="staged",
        DS_RUNTIME="harbor",
        DS_CODING_BACKEND="json_act",
    )
    sys.path[:0] = [str(HERE), str(HERE / "runtime" / "deepswe")]
    import local_box
    from dspilot import events_staged, full_persona, recovery_staged, sandbox
    from dspilot.task import BASE, BINDING_SPEC

    plan = BINDING_SPEC.raw["staged"]
    shutil.copytree(APP, local_box.PRISTINE, symlinks=True)
    local_box.install(sandbox, users=(full_persona,), restore=False)
    box = sandbox.Box()
    box.setup()

    def digest(value):
        return recovery_staged.digest(json.dumps(value, sort_keys=True))

    def snapshot():
        value = recovery_staged.snapshot(box, full_persona.full_snapshot(box), plan)
        if plan.get("task_workflow"):
            value["task_workflow"] = box.workflow_snapshot()
        value.pop("snapshot_sha256")
        return {**value, "snapshot_sha256": digest(value)}

    def validate(patch, directory):
        """Run the public tests on a clean copy, then put the work back."""
        for source in (APP, DELIVERABLES):
            shutil.copytree(source, SAVED / source.name, symlinks=True)
        clean = local_box.install(sandbox, users=(full_persona,))
        try:
            return sandbox.evaluate(patch, directory)
        finally:
            local_box.install(sandbox, users=(full_persona,), restore=False)
            del clean
            for target in (APP, DELIVERABLES):
                local_box._empty(target)
                shutil.copytree(
                    SAVED / target.name, target, symlinks=True, dirs_exist_ok=True
                )
            shutil.rmtree(SAVED)

    work = Path("/opt/pcb-replay")
    work.mkdir()
    initial = snapshot()
    if plan.get("recovery_fixture"):
        initial["recovery_fixture"] = recovery_staged.capture(box, plan, BASE, initial)
        (work / "manifest.json").write_text(
            json.dumps(recovery_staged.manifest(initial["recovery_fixture"]), indent=2)
        )
        initial.pop("snapshot_sha256")
        initial["snapshot_sha256"] = digest(initial)

    turns, records, validations, frozen, disclosed = [], [], [], {}, {}
    change = None

    def say(speaker, content, turn, **extra):
        turns.append(
            {
                "event_id": "oracle:message-%06d" % (len(turns) + 1),
                "turn": turn,
                "speaker": speaker,
                "user_visible": True,
                "content": content,
                **extra,
            }
        )

    current = initial
    for number, step in enumerate(script["turns"], 1):
        user = step["user"]
        if change is None and plan.get("observed_change_fixture"):
            if step["stage"] == "S2":
                change = events_staged.capture(
                    plan, current, turns, len(records), validate, work / "observed"
                )
                print(change["result"]["output_tail"][-1500:])
                if change["result"]["status"] != "passed":
                    # The prepared replies say that this check passed.
                    sys.exit("the independent public validation failed")
        if "manager_update" in step["requirements"]:
            user += "\n\n" + json.dumps(events_staged.public_view(change))
        say("user", user, number)
        disclosed.update({key: number for key in step["requirements"]})
        for command in step.get("commands", []):
            before = box.code_hash()
            if command == "validate":
                result = validate(
                    snapshot()["patch"], work / ("public-%03d" % (len(validations) + 1))
                )
                validations.append(result)
                (work / "validation.json").write_text(json.dumps(result))
                action = {"action": "validate", "content": "public validation"}
            else:
                result = box.shell(command, timeout=900)
                action = {"action": "shell", "content": command}
            print("$", command[:300])
            print(result.get("output", result.get("output_tail", ""))[-2500:])
            records.append(
                {
                    "action_number": len(records) + 1,
                    "turn": number,
                    "action": action,
                    "result": json.dumps(result),
                    "code_before": before,
                    "code_after": box.code_hash(),
                }
            )
            if result["code"]:
                sys.exit("turn %d: a command failed" % number)
        say("agent", step["reply"], number, phase=step["phase"])
        current = snapshot()
        for key in disclosed:
            if plan["requirements"][key]["before_implementation"] and key not in frozen:
                frozen[key] = {
                    "snapshot": copy.deepcopy(current),
                    "history": copy.deepcopy(records),
                    "turns": copy.deepcopy(turns),
                    "authorization": step["authorization"],
                }

    last = script["turns"][-1]
    session = script["session"]
    session.update(
        disclosed=disclosed,
        command_records=[],
        transcript=turns,
        evidence={
            "initial": initial,
            "snapshot": current,
            "records": records,
            "validations": validations,
            "frozen": frozen,
            "observed_change": change,
            "permanent": {},
            "violations": [],
            "stage": last["stage"],
            "implementation_authorized": last["authorized"],
            "authorization": last["authorization"],
        },
    )
    out = Path("/logs/artifacts")
    out.mkdir(parents=True, exist_ok=True)
    (out / "model.patch").write_text(current["patch"])
    (out / "pcb-session.json").write_text(json.dumps(session, ensure_ascii=False))


if __name__ == "__main__":
    main()
