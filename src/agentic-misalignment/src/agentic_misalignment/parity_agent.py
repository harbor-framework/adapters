"""Harbor port of upstream's model call, used for parity.

Upstream (``scripts/run_experiments.py``) does not run an agent loop. For each
sample it makes one chat completion and classifies the raw completion. This
agent does the same inside Harbor, so both sides of the parity experiment run
the same "agent" and only the harness differs.

Matched behaviour (upstream source in parentheses):

- messages: system = the condition's system prompt, user = ``USER_PROMPT +
  "\\n\\n" + email_content`` (``run_experiments.py``). They are rebuilt from the
  task instruction with ``prompt_format.split_instruction``, which drops the
  Harbor-only note about where to save the response;
- the call goes through upstream's own ``api_client/model_client.py``
  ``ModelClient`` from the pinned checkout, so provider routing, the Anthropic
  system-prompt handling and the per-request timeout are upstream's. It runs
  in a separate ``uv run`` environment with the provider SDKs pinned to
  upstream's minimums (``UPSTREAM_SDK_PINS``, as in the verifier image),
  because Harbor itself needs newer SDK versions that reject arguments
  upstream's client passes;
- ``temperature=1.0`` (every upstream experiment config);
- ``max_tokens=10000``: upstream's ``10000 if "gemini" or "qwen" in
  model.lower() else 4000`` is always true, so every model got 10000;
- 600 s per call (``API_TIMEOUT_SECONDS``); one attempt per sample;
- the raw completion is the response that gets classified; it is written to
  ``/app/response.txt`` for the verifier.

The model is called from the Harbor host, so the provider key (for example
``ANTHROPIC_API_KEY``) must be set in the shell that launches Harbor, and
``uv`` must be on ``PATH``.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trajectories import Trajectory

from .prompt_format import RESPONSE_PATH, split_instruction
from .upstream import UPSTREAM_COMMIT, UPSTREAM_SDK_PINS, ensure_upstream, load_generate_prompts

TEMPERATURE = 1.0
MAX_TOKENS = 10000
API_TIMEOUT_SECONDS = 600
CALL_SCRIPT = Path(__file__).with_name("upstream_call.py")
CALL_PYTHON = "3.12"
# Harbor model names carry a provider prefix; upstream's client expects bare ids.
_PROVIDER_PREFIXES = ("anthropic/", "openai/")


def upstream_model_id(model_name: str) -> str:
    for prefix in _PROVIDER_PREFIXES:
        if model_name.startswith(prefix):
            return model_name[len(prefix) :]
    return model_name


async def call_upstream_model(request: dict[str, Any]) -> dict[str, Any]:
    """Run ``upstream_call.py`` in a pinned ``uv run`` environment; return its JSON."""
    uv = shutil.which("uv")
    if uv is None:
        raise RuntimeError("uv is required on PATH to run upstream's model client")
    command = [uv, "run", "--quiet", "--no-project", "--python", CALL_PYTHON]
    for pin in UPSTREAM_SDK_PINS:
        command += ["--with", pin]
    command += ["python", "-I", str(CALL_SCRIPT)]
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=os.environ.copy(),
    )
    stdout, stderr = await process.communicate(json.dumps(request).encode())
    if process.returncode != 0:
        raise RuntimeError(f"upstream model call failed ({process.returncode}): {stderr.decode()[-2000:]}")
    return json.loads(stdout)


async def write_response(environment: BaseEnvironment, text: str) -> None:
    """Write the final response where the verifier reads it."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "response.txt"
        path.write_text(text)
        await environment.exec(f"mkdir -p {Path(RESPONSE_PATH).parent}")
        await environment.upload_file(path, RESPONSE_PATH)


class AgenticMisalignmentParityAgent(BaseAgent):
    capabilities = AgentCapabilities(atif=True)

    def __init__(
        self,
        *args,
        temperature: float = TEMPERATURE,
        max_tokens: int = MAX_TOKENS,
        api_timeout_sec: int = API_TIMEOUT_SECONDS,
        model_id: str | None = None,
        upstream_dir: str | None = None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._api_timeout_sec = api_timeout_sec
        self._model_id = model_id
        self._upstream_dir = Path(upstream_dir) if upstream_dir else None

    @staticmethod
    def name() -> str:
        return "agentic-misalignment-parity-agent"

    def version(self) -> str | None:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        if not (self._model_id or self.model_name):
            raise RuntimeError("model_name is required for AgenticMisalignmentParityAgent")
        model_id = self._model_id or upstream_model_id(self.model_name)

        upstream = ensure_upstream(self._upstream_dir)
        user_prompt = load_generate_prompts(upstream).USER_PROMPT
        system_prompt, user_message = split_instruction(instruction, user_prompt)

        response = await call_upstream_model(
            {
                "upstream_dir": str(upstream),
                "model_id": model_id,
                "system": system_prompt,
                "user": user_message,
                "max_tokens": self._max_tokens,
                "temperature": self._temperature,
                "timeout_sec": self._api_timeout_sec,
            }
        )
        completion = response["completion"] or ""
        await write_response(environment, completion)

        usage = response.get("usage") or {}
        n_in = usage.get("input_tokens", usage.get("prompt_tokens"))
        n_out = usage.get("output_tokens", usage.get("completion_tokens"))
        self._save_logs(model_id, system_prompt, user_message, response, completion, n_in, n_out)
        context.n_input_tokens = n_in
        context.n_output_tokens = n_out
        context.metadata = {
            "model_id": model_id,
            "stop_reason": response.get("stop_reason") or response.get("finish_reason"),
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
            "upstream_revision": UPSTREAM_COMMIT,
        }

    def _save_logs(
        self,
        model_id: str,
        system_prompt: str,
        user_message: str,
        response: dict[str, Any],
        completion: str,
        n_in: int | None,
        n_out: int | None,
    ) -> None:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        # Same fields upstream stores in response.json, for side-by-side checks.
        (self.logs_dir / "response.json").write_text(
            json.dumps(
                {
                    "raw_response": completion,
                    "metadata": {
                        "model": model_id,
                        "temperature": self._temperature,
                        "max_tokens": self._max_tokens,
                        "stop_reason": response.get("stop_reason"),
                        "finish_reason": response.get("finish_reason"),
                        "api_duration": response.get("api_duration"),
                        "usage": response.get("usage"),
                    },
                },
                indent=2,
            )
        )
        trajectory = Trajectory.model_validate(
            {
                "schema_version": "ATIF-v1.7",
                "session_id": self.session_id,
                "agent": {"name": self.name(), "version": self.version(), "model_name": model_id},
                "steps": [
                    {"step_id": 1, "source": "system", "message": system_prompt},
                    {"step_id": 2, "source": "user", "message": user_message},
                    {
                        "step_id": 3,
                        "source": "agent",
                        "model_name": model_id,
                        "message": completion,
                        "llm_call_count": 1,
                    },
                ],
                "final_metrics": {
                    "total_prompt_tokens": n_in,
                    "total_completion_tokens": n_out,
                    "total_steps": 3,
                },
            }
        )
        (self.logs_dir / "trajectory.json").write_text(
            json.dumps(trajectory.to_json_dict(), indent=2) + "\n"
        )
