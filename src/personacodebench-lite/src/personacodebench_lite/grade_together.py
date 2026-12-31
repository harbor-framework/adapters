"""Grade a SWE-Together task: the official test script plus the persona judge.

The judge, its prompt and its rules are the unmodified upstream modules in
``/tests/runtime``. Evidence is collected before the official tests run, so the
judge sees the repository as the agent left it.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

TESTS = Path("/tests")
LOGS = Path("/logs/verifier")
_JUDGE_SEC = 540


def official_tests(grading: dict) -> tuple[bool | None, list[str]]:
    """Run the official script. It reports a score; only a full score passes."""
    reward = LOGS / "reward.txt"
    for name in ("reward.txt", "gates.json"):
        (LOGS / name).unlink(missing_ok=True)
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("PCB_", "UV_", "PERSONACODEBENCH_"))
        and key != "VIRTUAL_ENV"
    }
    # Upstream runs this script offline. The judge needs the network here, so
    # keep the package managers from using it.
    env.update(PATH=os.environ["PCB_IMAGE_PATH"], PIP_NO_INDEX="1", GOPROXY="off")
    try:
        with (LOGS / "official.log").open("wb") as log:
            code = subprocess.run(
                ["bash", str(TESTS / "official.sh")],
                cwd=grading["workdir"],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=grading["test_timeout_sec"],
            ).returncode
        score = float(reward.read_text().strip())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        return None, [f"official_tests_error:{type(error).__name__}"]
    finally:
        # Never leave the script's partial score behind as the task reward.
        reward.unlink(missing_ok=True)
    (LOGS / "official-score.txt").write_text(f"{score}\n")
    if code or not 0 <= score <= 1:
        return None, [f"official_tests_error:exit_{code}"]
    return score == 1, []


def persona_grade(grading: dict, session: dict) -> dict:
    from roles import simulator_config
    from swe_together_pilot.persona_runtime import public_run, simulator
    from swe_together_pilot.persona_runtime.evaluation import seal_evidence

    async def no_style_audit(*args, **kwargs):
        # Upstream's style scores do not affect success.
        return {"status": "skipped", "affects_joint_success": False}

    simulator.audit_interaction = no_style_audit
    state = session["simulator"]
    collector = public_run.COLLECT.replace(
        "__FROZEN_BASE_COMMIT__", state["base_commit"]
    )
    artifacts = json.loads(
        subprocess.check_output(
            ["python3", "-c", collector],
            cwd=grading["workdir"],
            env={**os.environ, "PATH": os.environ["PCB_IMAGE_PATH"]},
        )
    )
    evidence = seal_evidence(
        artifacts, session["transcript"], session["command_records"]
    )
    binding = json.loads((TESTS / "persona" / "binding.json").read_text())
    settings = simulator_config()
    calls = public_run.Calls(
        {"judge": settings, "user_simulator": settings},
        LOGS,
        time.monotonic() + _JUDGE_SEC,
    )
    user = simulator.UserSimulator(binding, calls)
    known = {r["id"] for r in binding["persona"]["bound_evolved_requirements"]}
    if not set(session["disclosed"]) <= known:
        raise ValueError("the session names unknown requirements")
    user.history = session["transcript"]
    user.disclosed = session["disclosed"]
    user.native_disclosed = state["native_disclosed"]
    user.user_accepted = state["user_accepted"]
    user.invalid = list(session["invalid_reasons"])
    # As upstream, keep the verdict the user accepted if nothing changed since.
    user.verdicts = state["verdicts"]
    user._gate_met_evidence_revision = state["accepted_revision"]
    return asyncio.run(user.finish(evidence))


def main() -> int:
    sys.path[:0] = [
        str(TESTS),
        str(TESTS / "runtime"),
        str(TESTS / "runtime" / "together"),
    ]
    from outcome import decide, load_session, report

    grading = json.loads((TESTS / "persona" / "grading.json").read_text())
    session = load_session(grading["content_sha256"])
    summary = persona_grade(grading, session) if session else {}
    native, errors = official_tests(grading)
    if session is None and native is None:
        raise RuntimeError(f"official tests gave no verdict: {errors}")
    persona = {"met": True, "not_met": False}.get(summary.get("persona_status"))
    errors += [
        f"judge_error:{item['requirement_id']}:{item['judge_error']['error_type']}"
        for item in summary.get("requirements", [])
        if item.get("judge_error")
    ]
    return report(decide(native, persona, session, errors), summary)


if __name__ == "__main__":
    raise SystemExit(main())
