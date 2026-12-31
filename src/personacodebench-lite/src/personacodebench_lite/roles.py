"""API settings for the simulated user and the judge.

This file is also copied into each task's ``tests/`` directory, so the agent
and the verifier build the same configuration. Standard library only.
"""

import os

SIMULATOR_KEY_ENV = "PERSONACODEBENCH_SIMULATOR_API_KEY"
_DEFAULTS = {
    "PCB_SIMULATOR_API": "responses",
    "PCB_SIMULATOR_BASE_URL": "https://api.openai.com/v1",
    "PCB_SIMULATOR_MODEL": "gpt-6-luna",
    "PCB_SIMULATOR_REASONING_EFFORT": "medium",
}


def _setting(name: str) -> str:
    return os.environ.get(name) or _DEFAULTS[name]


def simulator_config() -> dict:
    """Upstream's default user-simulator settings, with environment overrides.

    Only the endpoint differs: upstream defaults to a private Azure host. The
    judge uses the same model and endpoint as the simulated user, as upstream.
    """
    return {
        "api": _setting("PCB_SIMULATOR_API"),
        "base_url": _setting("PCB_SIMULATOR_BASE_URL"),
        "model": _setting("PCB_SIMULATOR_MODEL"),
        "api_key_env": SIMULATOR_KEY_ENV,
        "strict_json_schema": True,
        "structured_output_mode": "json_schema",
        "structured_output_fallback": True,
        "timeout_sec": 300,
        "request_options": {
            "reasoning_effort": _setting("PCB_SIMULATOR_REASONING_EFFORT"),
            "max_output_tokens": 32768,
        },
    }
