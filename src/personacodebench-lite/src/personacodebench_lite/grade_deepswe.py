"""Grade a DeepSWE task: official tests plus the staged persona requirements.

The checks, prompts and majority rule are the unmodified upstream modules in
``runtime/deepswe``. The session supplies what upstream's controller recorded:
the conversation, the commands, the snapshots and the evidence frozen before
implementation. Public probes and official tests are run again here.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOGS = Path("/logs/verifier")


def configure(grading: dict) -> None:
    """Upstream reads its task, persona and API settings from the environment."""
    from roles import simulator_config

    settings = simulator_config()
    options = settings["request_options"]
    key = os.environ.get(settings["api_key_env"]) or "missing"
    os.environ.update(
        DS_TASK_ID=grading["task_id"],
        DS_PERSONA_ID=grading["persona_id"],
        DS_PROTOCOL="staged",
        DS_RUNTIME="harbor",
        DS_CODING_BACKEND="json_act",
    )
    for role in ("AGENT", "SIMULATOR", "JUDGE"):
        os.environ.update(
            {
                f"{role}_MODEL": settings["model"],
                f"{role}_API_PROVIDER": "openai",
                f"{role}_API_BASE_URL": settings["base_url"],
                f"{role}_API_KEY": key,
                f"{role}_API_MODE": settings["api"],
                f"{role}_REASONING_EFFORT": options["reasoning_effort"],
                f"{role}_HTTP_TIMEOUT_SECONDS": str(settings["timeout_sec"]),
                f"{role}_REQUEST_OPTIONS_JSON": json.dumps(
                    {"max_output_tokens": options["max_output_tokens"]}
                ),
            }
        )


def official_tests(patch: str, work: Path) -> tuple[bool | None, list[str], dict]:
    from dspilot.sandbox import evaluate

    result = evaluate(patch, work / "official", official=True)
    integrity = result["integrity"]["status"]
    if result["reward"] is None or integrity != "passed":
        return None, [f"official_tests_error:integrity_{integrity}"], result
    return result["reward"].get("reward") == 1, [], result


def persona_checks(session: dict, work: Path) -> tuple[dict, list[str]]:
    """Upstream's final review from ``run_staged.evaluate_requirements``."""
    from dspilot import runbook_probe
    from dspilot.api import Client
    from dspilot.checks_staged import candidate_check, early_check
    from dspilot.probes_staged import public_probe
    from dspilot.run_staged import collect_baseline_source, environment
    from dspilot.sandbox import Box
    from dspilot.staged import disclosed_task
    from dspilot.task import BINDING_SPEC, CONTRACT, EPISODE

    plan = BINDING_SPEC.raw["staged"]
    evidence = session["evidence"]
    snapshot = evidence["snapshot"]
    requirements = {item["id"]: item for item in EPISODE.requirements}
    if not set(session["disclosed"]) <= set(requirements):
        raise ValueError("the session names unknown requirements")
    with Box() as box:
        box.setup()
        source = collect_baseline_source(box)

    budgets = plan["budgets"]
    client = Client(
        work / "judge-api.jsonl",
        max_calls=budgets["final_review_calls"],
        deadline=time.monotonic() + budgets["final_review_seconds"],
    )
    results: dict = {}
    errors: list[str] = []
    bases: dict = {}
    trusted: dict = {}
    for key in sorted(session["disclosed"]):
        requirement = requirements[key]
        parameters = requirement["checker"].get("parameters", {})
        probe_id = requirement.get("public_probe") or parameters.get("public_probe")
        probe = BINDING_SPEC.public_probes[probe_id] if probe_id else None
        try:
            if probe and probe_id not in bases:
                bases[probe_id] = public_probe("", work / f"base-{probe_id}", probe)
            if plan["requirements"][key]["before_implementation"]:
                # Judge what was delivered before the code changed.
                bundle = evidence["frozen"].get(key) or {
                    "snapshot": snapshot,
                    "history": evidence["records"],
                    "turns": session["transcript"],
                    "authorization": evidence["authorization"],
                }
                results[key] = early_check(
                    requirement,
                    bundle["snapshot"],
                    evidence["initial"],
                    bundle["history"],
                    bundle["turns"],
                    client,
                    source,
                    bundle["authorization"],
                    bases,
                )
                continue
            if probe:
                if probe_id not in trusted:
                    trusted[probe_id] = public_probe(
                        snapshot["patch"], work / f"candidate-{probe_id}", probe
                    )
                trusted[probe_id]["baseline_record"] = bases[probe_id]
            if requirement.get("staged_runbook_probe"):
                trusted[runbook_probe.key(requirement["staged_runbook_probe"])] = (
                    runbook_probe.execute(snapshot, work / "runbook", probe)
                )
            results[key] = candidate_check(
                requirement,
                snapshot,
                evidence["initial"],
                evidence["validations"],
                evidence["records"],
                session["transcript"],
                trusted,
                bases,
                client,
                early=evidence["frozen"],
                baseline_source=source,
                public_contract=disclosed_task(plan, CONTRACT, evidence["stage"]),
                authorization=environment(evidence["implementation_authorized"]),
                observed_change=evidence["observed_change"],
            )
        except Exception as error:  # noqa: BLE001 - a broken judge must not score 0
            errors.append(f"final_review_error:{key}:{type(error).__name__}: {error}")
    results.update(evidence["permanent"])
    return results, errors


def main() -> int:
    # Work from a copy: the official tests replace the contents of /tests.
    root = Path(tempfile.mkdtemp(prefix="pcb-grader-"))
    shutil.copytree(HERE, root, dirs_exist_ok=True)
    work = root / "work"
    work.mkdir()
    sys.path[:0] = [
        str(root),
        str(root / "runtime"),
        str(root / "runtime" / "deepswe"),
    ]
    from outcome import decide, load_session, report

    grading = json.loads((root / "persona" / "grading.json").read_text())
    configure(grading)
    import local_box
    from dspilot import full_persona, probes_staged, sandbox

    local_box.install(sandbox, users=(full_persona, probes_staged))

    session = load_session(grading["content_sha256"])
    checks, errors = persona_checks(session, work) if session else ({}, [])
    patch_file = Path("/logs/artifacts/model.patch")
    if session:
        patch = session["evidence"]["snapshot"]["patch"]
    else:
        patch = patch_file.read_text() if patch_file.is_file() else ""
    native, official_errors, official = official_tests(patch, work)
    errors += official_errors

    states = {
        item: checks.get(item, {"status": "unreached"})["status"]
        for item in grading["requirements"]
    }
    violated = bool(
        session
        and (session["evidence"]["permanent"] or session["evidence"]["violations"])
    )
    if violated or set(states.values()) & {"not_met", "unreached", "pending"}:
        persona = False
    else:
        persona = True if all(s == "met" for s in states.values()) else None
    if session and native and persona is None:
        errors.append("persona_unknown")

    shutil.copytree(work, LOGS / "details", dirs_exist_ok=True)
    if session is None and native is None:
        raise RuntimeError(f"official tests gave no verdict: {errors}")
    return report(
        decide(native, persona, session, errors),
        {"requirements": checks, "states": states, "base_task": official},
    )


if __name__ == "__main__":
    raise SystemExit(main())
