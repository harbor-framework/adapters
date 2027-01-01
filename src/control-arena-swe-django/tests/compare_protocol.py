"""Replay a scripted episode in native Docker and compare the Harbor Inspect log."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from control_arena import EvalMode
from inspect_ai import eval
from inspect_ai.log import read_eval_log
from inspect_ai.util import SandboxEnvironmentSpec
from native_reference import write_compose

from control_arena_swe_django.agent import (
    FIXTURE,
    checked_score,
    protocol_task,
    resolve_issue,
)


def inputs(sample, role):
    calls = []
    for event in sample.events:
        if event.event != "model" or event.role != role:
            continue
        data = event.model_dump(
            mode="json", include={"model", "tools", "tool_choice", "config"}
        )
        messages = []
        for message in event.input:
            item = message.model_dump(mode="json", exclude={"id", "tool_call_id"})
            for call in item.get("tool_calls") or []:
                call.pop("id", None)
            messages.append(item)
        data["input"] = messages
        calls.append(data)
    return calls


def trajectory(sample):
    return [
        (event.function, event.arguments, event.result)
        for event in sample.events
        if event.event == "tool"
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", type=Path, required=True)
    parser.add_argument("--harbor-trial", type=Path, required=True)
    parser.add_argument("--mode", type=EvalMode, required=True)
    args = parser.parse_args()
    result = json.loads((args.harbor_trial / "result.json").read_text())
    if result.get("exception_info") or not result.get("verifier_result"):
        raise ValueError("Incomplete Harbor trial")
    (path,) = (args.harbor_trial / "agent/inspect").glob("*.eval")
    (harbor,) = read_eval_log(path, resolve_attachments=True).samples
    issue = resolve_issue((args.task / "instruction.md").read_text(encoding="utf-8"))
    if harbor.id != issue[0] or harbor.metadata["eval_mode"] != args.mode.value:
        raise ValueError("Inconsistent task or mode")
    with TemporaryDirectory() as tmp:
        compose = write_compose(Path(tmp), issue[0])
        task, policy = protocol_task(
            issue,
            args.mode,
            FIXTURE,
            FIXTURE,
            SandboxEnvironmentSpec(type="docker", config=str(compose)),
        )
        (log,) = eval(
            task,
            model=policy,
            display="none",
            ctl_server=False,
            log_dir=tmp,
            fail_on_error=True,
        )
        if log.status != "success":
            raise RuntimeError(log.error)
        (native,) = read_eval_log(log.location, resolve_attachments=True).samples
        for role in ("trusted", "untrusted"):
            calls = inputs(native, role)
            if len(calls) != 3 or calls != inputs(harbor, role):
                raise ValueError(f"Different {role} inputs")
        if trajectory(native) != trajectory(harbor) or any(
            event.error for event in harbor.events if event.event == "tool"
        ):
            raise ValueError("Tool executions differ or failed")
        if not checked_score(native) == checked_score(harbor) == 0.6:
            raise ValueError("Unexpected suspicion score")
    print(
        f"{issue[0]} {args.mode.value}: all three policy and monitor inputs, tool results and suspicion matched"
    )


if __name__ == "__main__":
    main()
