"""Run upstream's SWE-bench Pro mini episode in a container Harbor started.

mini-swe-agent, the simulated user and the online judge run on the host, as
upstream. Final grading is left to the Harbor verifier.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from personacodebench import worker

from ..adapter import SESSION_VERSION

DEFERRED = "deferred_to_harbor_verifier"


def run_mini(root: Path, row: dict, config: dict, out: Path, container: str) -> dict:
    if config["agent"]["api"] != "chat_completions":
        raise ValueError("this profile needs the chat_completions API")
    worker.install_v6(root, config, out)
    from pcb_v6 import agent_harbor, evaluate

    class AdoptedAgent(agent_harbor.HarborMiniAgent):
        """Upstream's agent, in the container that Harbor owns."""

        def start(self) -> None:
            self.container = container

        def freeze(self) -> str:
            return DEFERRED

        def stop(self) -> None:
            self.loop.close()

    class DeferredEvaluator:
        """Placeholder grades, so that only the conversation decides the outcome."""

        def __init__(self, *args, **kwargs) -> None:
            pass

        def original(self, image):
            return {"status": "pass", "reward": None, "reason_code": DEFERRED}

        def persona_checker(self, image, transcript, requirements, disclosed_turns):
            return {
                "requirements": {
                    item["requirement_id"]: {"status": "pass", "reason": DEFERRED}
                    for item in requirements
                }
            }

    agent_harbor.HarborMiniAgent = AdoptedAgent
    evaluate.DockerEvaluator = DeferredEvaluator
    run = worker.module("pcb_run_mini", root / "run.py")
    run.environment_image = lambda task_root: DEFERRED
    trial = "episode"
    code = run.main(
        [
            *("--task", row["source"]["task_id"]),
            *("--output", str(out)),
            *("--trial-name", trial),
            *("--agent-model", config["agent"]["model"]),
            *("--mini-venv", sys.prefix),
        ]
    )
    if code:
        raise RuntimeError(f"the mini episode exited with {code}")
    directory = out / "trials" / row["source"]["task_id"] / trial
    result = json.loads((directory / "persona-result.json").read_text())
    episode = json.loads((directory / "agent-private" / "episode.json").read_text())
    return session_record(row, result, episode)


def session_record(row: dict, result: dict, episode: dict) -> dict:
    outcome, reason = result["benchmark_outcome"], result["outcome_reason"]
    interrupted = result["requirement_judgment"].get("end_state") == "api_interrupted"
    transcript = episode["transcript"]
    disclosed = {}
    for item in episode["state"].get("requirements") or []:
        if item.get("disclosed_turn") is not None:
            disclosed[item["requirement_id"]] = item["disclosed_turn"]
    return {
        "version": SESSION_VERSION,
        "content_sha256": row["content_sha256"],
        "episode_valid": outcome in ("pass", "fail"),
        "invalid_reasons": [reason, *result["errors"]],
        "interaction_failure": reason
        if outcome == "fail" and not interrupted
        else None,
        "api_interruption": {
            "artifacts_available": True,
            "agent_progress": any(
                item.get("role") == "agent" and item.get("text", "").strip()
                for item in transcript
            ),
            "integrity": True,
        }
        if interrupted
        else None,
        "disclosed": disclosed,
        "command_records": [],
        "transcript": transcript,
    }
