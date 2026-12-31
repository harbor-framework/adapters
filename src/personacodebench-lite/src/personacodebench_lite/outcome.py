"""Upstream's outcome rules, shared by every grader.

Copied into each task's ``tests/`` directory. It runs on the task image's own
Python, so it uses the standard library only and avoids newer syntax.
"""

import json
import os
import sys

LOGS = "/logs/verifier"
SESSION = "/logs/artifacts/pcb-session.json"


def load_session(content_sha256):
    """Read the conversation record. Agents without the controller have none."""
    if not os.path.isfile(SESSION):
        return None
    with open(SESSION, encoding="utf-8") as handle:
        session = json.load(handle)
    if session["content_sha256"] != content_sha256:
        raise ValueError("the session belongs to a different task")
    return session


def decide(native, persona, session, evaluator_errors):
    """Combine the two grades (True, False or None when unknown).

    The reward is None when upstream calls the attempt invalid or an
    infrastructure error. Such attempts are not scored.
    """

    def outcome(status, reason):
        return {
            "status": status,
            "reason": reason,
            "reward": {"pass": 1.0, "fail": 0.0}.get(status),
            "native_pass": native,
            "persona_pass": persona,
        }

    if session is None:
        # An agent without the persona controller never hears the requirements.
        return outcome("fail", "no_persona_session")
    if session["interaction_failure"]:
        return outcome("fail", session["interaction_failure"])
    interruption = session["api_interruption"]
    if interruption:
        # Upstream's api-recovery-and-artifact-assessment-v1: work saved before
        # an early stop is graded, but only a complete pass earns credit.
        reason = interruption.get("reason", "api_interrupted")
        if not interruption["integrity"]:
            return outcome("invalid", reason)
        if not (interruption["artifacts_available"] and interruption["agent_progress"]):
            return outcome("infrastructure_error", reason)
        passed = native is True and persona is True
        return outcome("pass" if passed else "fail", reason)
    if not session["episode_valid"]:
        return outcome("invalid", "; ".join(session["invalid_reasons"]) or "unknown")
    if evaluator_errors:
        return outcome("invalid", "; ".join(evaluator_errors))
    if native and persona:
        return outcome("pass", "all_passed")
    return outcome("fail", "persona_not_met" if native else "native_fail")


def report(outcome, details):
    """Write the result, and a reward only when the attempt can be scored."""
    with open(os.path.join(LOGS, "result.json"), "w", encoding="utf-8") as handle:
        json.dump(dict(outcome, outcome=details), handle, ensure_ascii=False, indent=2)
    print(json.dumps(outcome, indent=2))
    if outcome["reward"] is None:
        print("Not scored: this attempt is not a valid evaluation.", file=sys.stderr)
        return 1
    with open(os.path.join(LOGS, "reward.txt"), "w") as handle:
        handle.write("%s\n" % outcome["reward"])
    return 0
