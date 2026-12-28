"""Harbor agent for OpenAI's public BrowseComp one-shot reference runner."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any, Literal, override

from openai import BadRequestError, OpenAI

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from .official import (
    OFFICIAL_CANDIDATE_MAX_TOKENS,
    OFFICIAL_CANDIDATE_MODEL,
    OFFICIAL_CANDIDATE_TEMPERATURE,
    OFFICIAL_SOURCE_REVISION,
    OFFICIAL_SYSTEM_MESSAGE,
)

SIMPLE_EVALS_SOURCE_REVISION = OFFICIAL_SOURCE_REVISION
UPSTREAM_REFERENCE_MODEL = OFFICIAL_CANDIDATE_MODEL
REFERENCE_SYSTEM_MESSAGE = OFFICIAL_SYSTEM_MESSAGE
REFERENCE_TEMPERATURE = OFFICIAL_CANDIDATE_TEMPERATURE
REFERENCE_MAX_TOKENS = OFFICIAL_CANDIDATE_MAX_TOKENS
BAD_REQUEST_RESPONSE = "No response (bad request)."
RESPONSE_PATH = "/app/response.txt"
PROTOCOL = "openai-simple-evals-compatible-one-shot"
# Only the families upstream's sampler was written for keep its ``max_tokens``
# request. Every later model gets the current shape, so a new model family
# needs no change here.
LEGACY_CHAT_PARAMETER_MODEL_PREFIXES = ("gpt-3.5", "gpt-4")
UNSUPPORTED_PARAMETER_CODES = ("unsupported_parameter", "unsupported_value")


class BrowseCompReferenceAgent(BaseAgent):
    """Run a candidate model with the one-shot ``simple-evals`` protocol.

    No tools or reasoning loop. Transport failures follow the public sampler's
    unbounded exponential retry, bounded externally by Harbor's agent timeout.
    Models after GPT-4 require ``max_completion_tokens`` and ``reasoning_effort``
    ``"none"`` to keep the runner's temperature and completion shape. A model
    that refuses one of those values is sent the closest value it accepts, and
    the result records the change; such a run is not the upstream protocol.
    """

    @staticmethod
    @override
    def name() -> str:
        return "browsecomp-simple-evals-one-shot"

    @override
    def version(self) -> str:
        return f"0.1.0+simple-evals.{SIMPLE_EVALS_SOURCE_REVISION[:12]}"

    @override
    async def setup(self, environment: BaseEnvironment) -> None:
        return

    def _api_model(self) -> str:
        if not self.model_name:
            raise ValueError(
                "BrowseComp one-shot mode requires an explicit OpenAI candidate model"
            )
        requested_model = self.model_name
        if requested_model.startswith("openai/"):
            requested_model = requested_model.removeprefix("openai/")
        elif "/" in requested_model:
            raise ValueError(
                "BrowseComp one-shot mode only supports OpenAI candidate models"
            )
        return requested_model

    @staticmethod
    def _request_parameters(
        model: str, messages: list[dict[str, str]]
    ) -> dict[str, Any]:
        parameters: dict[str, Any] = {
            "model": model,
            "messages": messages,
        }
        parameters["temperature"] = REFERENCE_TEMPERATURE
        if model.startswith(LEGACY_CHAT_PARAMETER_MODEL_PREFIXES):
            parameters["max_tokens"] = REFERENCE_MAX_TOKENS
        else:
            parameters["max_completion_tokens"] = REFERENCE_MAX_TOKENS
            parameters["reasoning_effort"] = "none"
        return parameters

    @staticmethod
    def _relax(parameters: dict[str, Any], exc: BadRequestError) -> bool:
        """Replace a sampling value the model refuses with the closest it accepts.

        Covers the two refusals observed on GPT-6 models: reasoning that cannot
        be disabled, and reasoning models that only take the default temperature.
        Each parameter changes at most once.
        """
        if getattr(exc, "code", None) != "unsupported_value":
            return False
        param = getattr(exc, "param", None)
        if param == "reasoning_effort" and parameters.get(param) == "none":
            parameters[param] = "low"
        elif param == "temperature" and param in parameters:
            del parameters[param]
        else:
            return False
        return True

    def _api_key(self) -> str:
        api_key = self.extra_env.get("OPENAI_API_KEY") or os.environ.get(
            "OPENAI_API_KEY"
        )
        if not api_key:
            raise ValueError(
                "OPENAI_API_KEY is required by the BrowseComp reference agent"
            )
        return api_key

    async def _sample(
        self,
        client: Any,
        *,
        request_parameters: dict[str, Any],
    ) -> tuple[
        str,
        Any | None,
        int,
        str | None,
        Literal["ok", "bad_request"],
    ]:
        trial = 0
        while True:
            try:
                response = await asyncio.to_thread(
                    client.chat.completions.create,
                    **request_parameters,
                )
                content = response.choices[0].message.content
                if content is None:
                    raise ValueError("OpenAI API returned empty response; retrying")
                return (
                    content,
                    response.usage,
                    trial,
                    getattr(response, "model", None),
                    "ok",
                )
            except BadRequestError as exc:
                if getattr(exc, "code", None) in UNSUPPORTED_PARAMETER_CODES:
                    if self._relax(request_parameters, exc):
                        self.logger.warning(
                            "BrowseComp reference request relaxed for %s: %s",
                            request_parameters["model"],
                            exc,
                        )
                        continue
                    # A request the model can never accept is a configuration
                    # error, not an answer: fail the trial instead of scoring
                    # the upstream sentinel as a wrong answer.
                    raise
                self.logger.debug("BrowseComp reference bad request: %s", exc)
                return BAD_REQUEST_RESPONSE, None, trial, None, "bad_request"
            except Exception as exc:
                delay_sec = 2**trial
                self.logger.debug(
                    "BrowseComp reference call failed; retry %d in %d seconds: %s",
                    trial,
                    delay_sec,
                    exc,
                )
                await asyncio.sleep(delay_sec)
                trial += 1

    @staticmethod
    def _populate_usage(context: AgentContext, usage: Any | None) -> None:
        if usage is None:
            return
        context.n_input_tokens = getattr(usage, "prompt_tokens", None)
        context.n_output_tokens = getattr(usage, "completion_tokens", None)
        prompt_details = getattr(usage, "prompt_tokens_details", None)
        if prompt_details is not None:
            context.n_cache_tokens = getattr(prompt_details, "cached_tokens", None)

    @override
    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        model = self._api_model()
        client = OpenAI(api_key=self._api_key())
        messages = [
            {"role": "system", "content": REFERENCE_SYSTEM_MESSAGE},
            {"role": "user", "content": instruction},
        ]
        request_parameters = self._request_parameters(model, messages)
        requested_parameters = dict(request_parameters)
        (
            response_text,
            usage,
            transport_retries,
            actual_model,
            request_status,
        ) = await self._sample(client, request_parameters=request_parameters)

        self.logs_dir.mkdir(parents=True, exist_ok=True)
        local_response_path = self.logs_dir / Path(RESPONSE_PATH).name
        # newline="\n" keeps the upload byte-for-byte on Windows hosts too.
        local_response_path.write_text(response_text, encoding="utf-8", newline="\n")
        await environment.upload_file(local_response_path, RESPONSE_PATH)

        self._populate_usage(context, usage)
        adjustments = {
            key: {"requested": value, "sent": request_parameters.get(key)}
            for key, value in requested_parameters.items()
            if request_parameters.get(key) != value
        }
        context.metadata = {
            "protocol": PROTOCOL + ("+relaxed-sampling" if adjustments else ""),
            "source_revision": SIMPLE_EVALS_SOURCE_REVISION,
            "api": "chat.completions",
            "requested_model": model,
            "actual_model": actual_model or model,
            "sampling_parameters": {
                key: value
                for key, value in request_parameters.items()
                if key not in {"model", "messages"}
            },
            "upstream_reference_profile": {
                "model": UPSTREAM_REFERENCE_MODEL,
                "temperature": REFERENCE_TEMPERATURE,
                "max_tokens": REFERENCE_MAX_TOKENS,
            },
            "tools": [],
            "n_logical_samples": 1,
            # Each relaxed value cost one refused request.
            "n_api_attempts": transport_retries + 1 + len(adjustments),
            "transport_retries": transport_retries,
            "request_status": request_status,
        }
        if adjustments:
            context.metadata["sampling_adjustments"] = adjustments
