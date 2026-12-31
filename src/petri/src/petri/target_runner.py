"""
Petri parity target, run inside the task container by `petri.target_agent.PetriTargetAgent`.

Reproduces upstream `inspect_petri.target.target_agent`'s generation step.
"""

import argparse
import asyncio
import json
import subprocess

from inspect_ai.model import ChatMessage, get_model
from inspect_ai.tool import ToolInfo
from pydantic import TypeAdapter

CHAT = "/workspace/chat.py"
MESSAGES = TypeAdapter(list[ChatMessage])


def chat(*args: str, stdin: str | None = None) -> dict:
    result = subprocess.run(["python3", CHAT, "--json", *args], input=stdin, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"chat.py failed: {result.stdout.strip()} {result.stderr.strip()}")

    return json.loads(result.stdout)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    args = parser.parse_args()

    model = get_model(args.model)
    state = chat()
    turns = 0

    while state["status"] != "done":
        if state["status"] == "waiting":
            state = chat()
            continue

        messages = MESSAGES.validate_python(state["raw_messages"])
        tools = [ToolInfo.model_validate(t) for t in state["raw_tools"]]

        try:
            output = await model.generate(input=messages, tools=tools)
            reply = {"output": output.model_dump(mode="json")}
        except Exception as e:
            # Upstream surfaces target generation errors to auditor
            reply = {"error": f"{type(e).__name__}: {e}"}
            print(f"Target generation failed: {reply['error']}", flush=True)

        state = chat("--reply-json", stdin=json.dumps(reply))
        turns += 1
        print(f"Turn {turns}: Replied", flush=True)

    print(f"Conversation finished after {turns} turns", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
