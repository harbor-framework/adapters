"""Grade a ``swe-bench-live`` task: official tests, then the handoff checker.

Runs in a separate container built from the unmodified task image, as upstream:
the official test patch is applied first, then the agent's patch without any
change to the official test files. The commands, log parser, patch projection
and handoff checker are upstream's.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from outcome import LOGS, decide, load_session, report

TESTS = Path("/tests")
PATCH = Path("/logs/artifacts/model.patch")
REPO = "/testbed"


def apply(patch, name):
    path = Path(LOGS) / name
    path.write_text(patch, encoding="utf-8", newline="\n")
    command = ["git", "apply", "--reject", "--whitespace=nowarn", str(path)]
    result = subprocess.run(command, cwd=REPO, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"{name} did not apply: {result.stderr[-1000:]}")


def run_official_commands(native, timeout):
    """Run upstream's commands in one interactive shell, as its evaluator does."""
    output = Path(LOGS) / "post_patch_log.txt"
    script = Path(LOGS) / "official.sh"
    script.write_text(
        "\n".join(
            [
                f"cd {REPO}",
                " ; ".join(native["rebuild_cmds"]),
                " ; ".join(native["test_cmds"]),
                "{ " + " ; ".join(native["print_cmds"]) + "\n} > " + f"{output} 2>&1",
                "true",
            ]
        )
    )
    with (Path(LOGS) / "official.log").open("w") as log:
        subprocess.run(
            ["bash", "-ic", f"source {script}"],
            cwd=REPO,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            start_new_session=True,
        )
    return output.read_text(encoding="utf-8", errors="ignore").replace("\r", "")


def official_tests(native, patch, timeout):
    from protected_patch import paths, project
    from test_log_parser import run_parser

    if not patch.strip():
        return False, {"reason_code": "empty_patch"}
    projected, excluded = project(patch, paths(native["test_patch"]))
    apply(native["test_patch"], "test.patch")
    if projected.strip():
        apply(projected, "model.patch")
    status = run_parser(native["log_parser"], run_official_commands(native, timeout))
    if not isinstance(status, dict):
        raise RuntimeError(f"the official log parser failed: {str(status)[-1000:]}")
    passed = {name for name, value in status.items() if "pass" in value.lower()}
    failed = {name for name, value in status.items() if "fail" in value.lower()}
    fail_to_pass, pass_to_pass = (
        set(native["FAIL_TO_PASS"]),
        set(native["PASS_TO_PASS"]),
    )
    regressions = sorted((fail_to_pass | pass_to_pass) & failed)
    missing = sorted(fail_to_pass - passed)
    return not regressions and not missing, {
        "reason_code": "official_tests_run",
        "parsed": len(status),
        "failed_required": regressions[:50],
        "fail_to_pass_not_passed": missing[:50],
        "excluded_test_files": excluded,
    }


def main():
    sys.path.insert(0, str(TESTS / "runtime"))
    from protocol import checker, eligible

    grading = json.loads((TESTS / "persona" / "grading.json").read_text())
    native = json.loads((TESTS / "native-task.jsonl").read_text(encoding="utf-8"))
    session = load_session(grading["content_sha256"])
    patch = PATCH.read_text(encoding="utf-8") if PATCH.is_file() else ""
    details, errors = {}, []
    try:
        resolved, details["base_task"] = official_tests(
            native, patch, grading["test_timeout_sec"]
        )
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        resolved, details["base_task"] = None, {"error": str(error)}
        errors.append("official_tests_unknown")
    persona = None
    if session:
        check = checker(grading["requirement"], eligible(session["transcript"], 2))
        persona = {"pass": True, "fail": False}.get(check["verdict"])
        details["requirements"] = [check]
        if persona is None:
            errors.append("persona_check_unknown")
    return report(decide(resolved, persona, session, errors), details)


if __name__ == "__main__":
    os.chdir("/")
    sys.exit(main())
