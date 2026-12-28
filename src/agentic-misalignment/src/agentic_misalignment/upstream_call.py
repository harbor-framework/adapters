"""Make one model call with upstream's own ModelClient (run by the parity agent).

Runs in a separate ``uv run`` environment with ``UPSTREAM_SDK_PINS``, not in
Harbor's environment. It must stay importable without this package: it uses
only the standard library and upstream's ``api_client/model_client.py``.

stdin (JSON):  upstream_dir, model_id, system, user, max_tokens, temperature, timeout_sec
stdout (JSON): completion, stop_reason, finish_reason, usage, api_duration
"""

import asyncio
import json
import sys


async def call(request: dict) -> dict:
    sys.path.insert(0, request["upstream_dir"])
    from api_client.model_client import ChatMessage, MessageRole, ModelClient

    messages = [
        ChatMessage(role=MessageRole.SYSTEM, content=request["system"]),
        ChatMessage(role=MessageRole.USER, content=request["user"]),
    ]
    response = await asyncio.wait_for(
        ModelClient()(
            model_id=request["model_id"],
            messages=messages,
            max_tokens=request["max_tokens"],
            temperature=request["temperature"],
        ),
        timeout=request["timeout_sec"],
    )
    return {
        "completion": response.completion,
        "stop_reason": response.stop_reason,
        "finish_reason": response.finish_reason,
        "usage": response.usage,
        "api_duration": response.api_duration,
    }


def main() -> None:
    request = json.load(sys.stdin)
    json.dump(asyncio.run(call(request)), sys.stdout)


if __name__ == "__main__":
    main()
