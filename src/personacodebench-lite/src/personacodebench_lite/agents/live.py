"""Run upstream's SWE-bench-Live episode in a container Harbor started.

Final grading is left to the Harbor verifier. Upstream's check that the
reference patch passes is not repeated before each episode; the oracle run
covers it.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

from personacodebench import swe_live

from ..adapter import SESSION_VERSION

DEFERRED = "deferred_to_harbor_verifier"


def run_live(root: Path, row: dict, config: dict, out: Path, container: str) -> dict:
    support = swe_live.install_live(root, config, out)

    def start(self):
        self.name = container
        return container

    captured = {}

    def official(self, patch):
        captured["patch"] = patch
        return "pass", DEFERRED, {"reward": 1}

    support.Runtime.start = start
    support.Runtime.remove = lambda self: None
    support.Checkers.official = official
    import run

    run.gold_proof = lambda *args: {"status": DEFERRED}
    # Upstream looks the image up by tag to record its identity.
    image = row["environment"]["agent"]["image"]
    subprocess.run(["docker", "pull", "-q", image], check=True)

    task = root / "tasks" / row["source"]["task_id"]
    episode = out / "episode"
    run.main(
        swe_live.live_episode_argv(
            task,
            row,
            config,
            SimpleNamespace(
                gold_dir=out,
                sample_seconds=float(
                    os.environ["PERSONACODEBENCH_INTERACTION_SECONDS"]
                ),
                deadline_monotonic=None,
                output_dir=episode,
            ),
        )
    )
    result = json.loads((episode / "persona-result.json").read_text())
    return session_record(row, result, episode, captured.get("patch"))


def session_record(row: dict, result: dict, episode: Path, patch: str | None) -> dict:
    transcript_path = episode / "transcript.json"
    transcript = (
        json.loads(transcript_path.read_text()) if transcript_path.is_file() else []
    )
    termination = result.get("termination")
    failure = None
    if termination == "interaction_timeout":
        failure = "total_timeout"
    elif termination == "turn_budget_exhausted":
        failure = "requirement_not_satisfied_online"
    interrupted = termination == "api_interrupted"
    return {
        "version": SESSION_VERSION,
        "content_sha256": row["content_sha256"],
        "episode_valid": result["benchmark_outcome"] in ("pass", "fail"),
        "invalid_reasons": [
            str(reason)
            for reason in (termination, result.get("error_type"), result.get("error"))
            if reason
        ],
        "interaction_failure": failure,
        "api_interruption": {
            "artifacts_available": patch is not None,
            "agent_progress": bool(patch)
            or any(m["role"] == "agent" and m["text"].strip() for m in transcript),
            "integrity": True,
        }
        if interrupted
        else None,
        "disclosed": {"R1": 2} if len(transcript) >= 3 else {},
        "command_records": [],
        "transcript": transcript,
        "patch": patch or "",
    }
