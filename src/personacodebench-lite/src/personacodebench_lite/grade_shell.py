"""Grade one task inside its container: official tests plus persona requirements.

The checks, prompts and majority rule are the unmodified upstream modules in
``/tests/runtime``. Upstream runs each check in a fresh container made from the
final snapshot. Here they run in the task container itself, so evidence is
collected before the official tests add their files.

``/logs/artifacts/pcb-session.json`` supplies only what happened: the conversation,
the commands and which requirements were disclosed. Requirement text and rubrics
always come from ``/tests``.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

TESTS = Path("/tests")
LOGS = Path("/logs/verifier")
SNAPSHOT = "harbor-final"
FINAL_TURN = 99


def load_disclosed(grading: dict) -> dict | None:
    from outcome import load_session

    session = load_session(grading["content_sha256"])
    if session is not None:
        known = {item["ref"] for item in grading["requirements"]}
        if not set(session["disclosed"]) <= known:
            raise ValueError("the session names unknown requirements")
    return session


def child_env(grading: dict) -> dict[str, str]:
    """The image's own environment, without the grader's Python or the API key."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("PCB_", "UV_", "PERSONACODEBENCH_"))
        and key not in {"VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME"}
    }
    env["PATH"] = os.environ["PCB_IMAGE_PATH"]
    if grading["repository"] == "gravitational/teleport":
        # Upstream's teleport-verifier-go-parallelism-v1 setting.
        env.update(GOMAXPROCS=str(grading["cpus"]), GOFLAGS="-p=1")
    return env


def local_runner(env: dict[str, str]):
    """Stand in for upstream's one-container-per-check helper."""

    def run(image, script, mounts=None, timeout=1800.0, **_ignored):
        for mount in mounts or []:
            target = Path(mount.target)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(mount.source, target)
        # Files, not pipes: a server left running by the tests would hold a pipe
        # open after the check itself has finished.
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            process = subprocess.Popen(
                ["/bin/bash", "-c", script],
                cwd="/app",
                env=env,
                stdout=out,
                stderr=err,
                start_new_session=True,
            )
            try:
                code = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                code = 124
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            texts = []
            for stream in (out, err):
                stream.seek(0)
                texts.append(stream.read().decode("utf-8", errors="replace"))
        return code, texts[0], texts[1]

    return run


def limit_cpus(count: int) -> None:
    """Match upstream's cpuset, so tests do not start one worker per host CPU."""
    visible = sorted(os.sched_getaffinity(0))
    os.sched_setaffinity(0, random.sample(visible, min(len(visible), max(1, count))))


def judge_client():
    """Upstream's judge, using the simulated user's API settings."""
    import tb2_persona_pilot.llm as base
    from llm import CallLog, Llm
    from personacodebench.api import RoleAPI
    from roles import simulator_config

    config = {"judge": simulator_config()}
    settings = config["judge"]
    base.resolve_model = lambda name: base.ModelSpec(
        settings["model"],
        "azure_responses",
        settings["base_url"],
        settings["api_key_env"],
        settings["strict_json_schema"],
        {},
        {},
    )

    def respond(self, messages, max_output_tokens, schema, schema_name):
        data = RoleAPI(config, "judge", LOGS / "api").raw(
            messages, schema, schema_name, max_output_tokens
        )
        return data["text"], (data["input_tokens"], data["output_tokens"]), {}

    base.Llm._azure_responses = respond
    return Llm(
        model=settings["model"], call_log=CallLog(path=LOGS / "judge_calls.jsonl")
    )


def grade(grading: dict, session: dict | None) -> tuple[dict, dict]:
    import dockerx
    from checkers import CheckerRegistry
    from outcome import decide
    from verifier import verify_outcome

    dockerx.run_ephemeral = local_runner(child_env(grading))
    disclosed = session["disclosed"] if session else {}
    transcript = session["transcript"] if session else []
    checkers = CheckerRegistry(
        TESTS,
        LOGS,
        base_commit=grading["base_commit"],
        judge_llm=judge_client() if disclosed else None,
    )
    checkers.command_records = list(session["command_records"]) if session else []
    entries = {
        item["ref"]: SimpleNamespace(
            ref=item["ref"],
            id=item["id"],
            statement=item["statement"],
            checker=item["checker"],
            source=item["source"],
            activation_status="active",
            introduced_turn=disclosed[item["ref"]]["introduced_turn"],
            claimed=disclosed[item["ref"]]["claimed"],
        )
        for item in grading["requirements"]
        if item["ref"] in disclosed
    }

    # verify_outcome runs the official tests first. Results are cached by check,
    # parameters and snapshot, so running the rubric checks now grades the tree
    # as the agent left it, and verify_outcome then reuses those results.
    for entry in entries.values():
        checkers.run(
            entry.checker["id"],
            entry.checker["version"],
            entry.checker["parameters"],
            SNAPSHOT,
            f"final:{SNAPSHOT}",
            FINAL_TURN,
            context={
                "statement": entry.statement,
                "introduced_turn": entry.introduced_turn,
                "satisfaction": entry.source.get("satisfaction_policy", {}),
                "transcript": transcript,
            },
        )
    ledger = SimpleNamespace(entries=entries, record_check=lambda *args: None)
    result = verify_outcome(
        ledger, checkers, SNAPSHOT, SNAPSHOT, FINAL_TURN, transcript=transcript
    )

    base = result["base_task"]
    native = {"pass": True, "fail": False}.get(base["status"])
    states = [item["status"] for item in result["evolved_requirements"]]
    if "not_met" in states:
        persona = False
    else:
        persona = True if states and all(s == "met" for s in states) else None
    errors = [
        f"requirement_evaluator_error:{item['requirement']}:{item['reason_code']}"
        for item in result["evolved_requirements"]
        if item["evidence"].get("error_category")
    ]
    if native is None:
        errors.append(f"base_evaluation_unknown:{base.get('reason_code')}")
    if session is None and native is None:
        raise RuntimeError(f"official tests gave no verdict: {errors}")
    return decide(native, persona, session, errors), result


def main() -> int:
    sys.path[:0] = [
        str(TESTS / "runtime" / "shell" / "runner"),
        str(TESTS / "runtime" / "shell"),
        str(TESTS / "runtime"),
        str(TESTS),
    ]
    grading = json.loads((TESTS / "persona" / "grading.json").read_text())
    limit_cpus(int(grading["cpus"]))
    from outcome import report

    return report(*grade(grading, load_disclosed(grading)))


if __name__ == "__main__":
    raise SystemExit(main())
