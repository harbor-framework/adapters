"""Run the pinned OpenRCA controller in a Harbor task container."""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from openai import OpenAI

if __package__:
    from .upstream_prompts import (
        agent_prompt,
        basic_prompt_Bank,
        basic_prompt_Market,
        basic_prompt_Telecom,
    )
    from .upstream_runtime import bridge, controller
else:
    from upstream_prompts import (
        agent_prompt,
        basic_prompt_Bank,
        basic_prompt_Market,
        basic_prompt_Telecom,
    )
    from upstream_runtime import bridge, controller


def _extract_section(markdown: str, heading: str) -> str:
    pattern = rf"^## {re.escape(heading)}\s*\n+(.*?)(?=\n## |\Z)"
    match = re.search(pattern, markdown, flags=re.MULTILINE | re.DOTALL)
    return match.group(1).strip() if match else ""


def _normalize_model(model: str, base_url: str | None = None) -> str:
    if base_url and "openrouter" in base_url.lower():
        if model.startswith("openrouter/"):
            return model.split("/", 1)[1]
        return model
    if model.startswith("openai/"):
        return model.split("/", 1)[1]
    if model.startswith("openrouter/"):
        return model.split("/", 1)[1]
    return model


def _extract_system(markdown: str) -> str:
    system = _extract_section(markdown, "System")
    first_line = system.splitlines()[0].strip() if system else ""
    if first_line.startswith("Market/cloudbed-1"):
        return "Market/cloudbed-1"
    if first_line.startswith("Market/cloudbed-2"):
        return "Market/cloudbed-2"
    if first_line.startswith("Market"):
        if "cloudbed-2" in markdown:
            return "Market/cloudbed-2"
        return "Market/cloudbed-1"
    if first_line.startswith("Telecom"):
        return "Telecom"
    return "Bank"


def _extract_failure_dates(markdown: str) -> list[str]:
    dates = set()
    for match in re.finditer(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", markdown):
        dates.add(match.group(0)[:10].replace("-", "_"))
    if not dates:
        match = re.search(
            r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, \d{4}\b",
            _extract_section(markdown, "Task"),
        )
        if match:
            dates.add(
                datetime.strptime(match.group(), "%B %d, %Y").strftime("%Y_%m_%d")
            )
    return sorted(dates)


def _prepare_upstream_compat_paths(
    markdown: str, *, workspace: Path = Path("/workspace")
) -> None:
    """Expose flat Harbor telemetry through upstream OpenRCA-style paths."""

    telemetry_root = workspace / "telemetry"
    if not telemetry_root.exists():
        return

    system = _extract_system(markdown)
    target = workspace / "dataset" / system / "telemetry"
    target.parent.mkdir(parents=True, exist_ok=True)
    # The image links this path to telemetry_root. Replace the link with a
    # separate directory so dated links never point back inside their parent.
    if target.is_symlink():
        target.unlink()
    target.mkdir(exist_ok=True)

    if any((telemetry_root / name).is_dir() for name in ("metric", "trace", "log")):
        # A single-day task is flat, even when its interval ends at midnight.
        dates = _extract_failure_dates(markdown)[:1]
        date_sources = [(date, telemetry_root) for date in dates]
    else:
        date_sources = [
            (path.name, path)
            for path in telemetry_root.iterdir()
            if path.is_dir() and re.fullmatch(r"\d{4}_\d{2}_\d{2}", path.name)
        ]
    for date_dir, source in date_sources:
        dated = target / date_dir
        if not dated.exists():
            dated.symlink_to(source, target_is_directory=True)


def _system_prompts(markdown: str) -> tuple[str, str]:
    system = _extract_system(markdown)
    if system == "Bank":
        prompt = basic_prompt_Bank
    elif system == "Telecom":
        prompt = basic_prompt_Telecom
    else:
        prompt = basic_prompt_Market
    return prompt.schema, prompt.cand


class ChatClient:
    def __init__(self, model: str, temperature: float) -> None:
        api_key = os.environ.get("OPENAI_API_KEY") or os.environ.get(
            "OPENROUTER_API_KEY"
        )
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY or OPENROUTER_API_KEY is required")

        client_args: dict[str, str] = {"api_key": api_key}
        base_url = os.environ.get("OPENAI_BASE_URL")
        if base_url:
            client_args["base_url"] = base_url
        self.client = OpenAI(**client_args)
        self.model = _normalize_model(model, base_url)
        self.temperature = temperature
        self.input_tokens = 0
        self.output_tokens = 0

    def complete(self, messages: list[dict[str, str]]) -> str | None:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }
        for _ in range(3):
            try:
                response = self.client.chat.completions.create(**kwargs)
                usage = getattr(response, "usage", None)
                if usage is not None:
                    self.input_tokens += getattr(usage, "prompt_tokens", 0) or 0
                    self.output_tokens += getattr(usage, "completion_tokens", 0) or 0
                return response.choices[0].message.content
            except Exception as exc:
                if "429" in str(exc):
                    time.sleep(1)
                    continue
                raise
        return None


def run_agent(args: argparse.Namespace) -> dict[str, Any]:
    instruction_markdown = Path(args.instruction_file).read_text()
    _prepare_upstream_compat_paths(instruction_markdown)
    objective = _extract_section(instruction_markdown, "Task") or instruction_markdown
    schema, candidates = _system_prompts(instruction_markdown)
    chat = ChatClient(model=args.model, temperature=args.temperature)
    kernel = bridge.SandboxedKernel()
    bridge.set_client(chat)
    try:
        answer, trajectory, prompt = controller._control_loop(
            objective,
            "",
            agent_prompt,
            SimpleNamespace(schema=schema, cand=candidates),
            logging.getLogger(__name__),
            args.max_steps,
            5,
            kernel,
        )
    finally:
        kernel.close()
        bridge.set_client(None)

    if answer == "Token length exceeds. No root cause found.":
        status = "context_length_exceeded"
    elif answer == "Sandbox execution terminated. No root cause found.":
        status = "sandbox_terminated"
    elif any(
        "Now, the maximum steps of your reasoning have been reached."
        in message["content"]
        for message in prompt
        if message["role"] == "user"
    ):
        status = "max_steps_reached"
    else:
        status = "completed"
    Path(args.output).write_text(answer + "\n")
    payload = {
        "status": status,
        "model": chat.model,
        "input_tokens": chat.input_tokens,
        "output_tokens": chat.output_tokens,
        "prompt": prompt,
        "trajectory": trajectory,
        "answer": answer,
    }
    logs_dir = Path(args.logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)
    (logs_dir / "openrca-parity-agent.json").write_text(json.dumps(payload, indent=2))
    return payload


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--instruction-file", required=True)
    parser.add_argument("--model")
    parser.add_argument("--output", default="/workspace/answer.txt")
    parser.add_argument("--logs-dir", default="/logs/agent")
    parser.add_argument("--max-steps", type=int, default=25)
    parser.add_argument("--temperature", type=float, default=0.0)
    args = parser.parse_args()
    if not args.model:
        parser.error("--model is required")
    return args


if __name__ == "__main__":
    parsed_args = parse_args()
    run_agent(parsed_args)
