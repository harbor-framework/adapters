"""Grade a ``swe-bench-pro-mini`` task: official tests, then the persona checker.

Both programs are upstream's. Upstream runs each in a fresh container made from
the final snapshot. Here both run in the task container, so the repository is
restored from a copy in between. Standard library only: this runs on the task
image's own Python.
"""

import json
import os
import shutil
import subprocess
import sys

from outcome import LOGS, decide, load_session, report

TESTS = "/tests"
REPO = "/app"
COPY = "/opt/pcb-final-app"


def official_tests(base_commit):
    # Files, not pipes: a server left running by the tests would hold a pipe open.
    log = os.path.join(LOGS, "checker.out")
    with open(log, "w") as handle:
        subprocess.call(
            [
                "python3",
                TESTS + "/checker_driver.py",
                "--mode",
                "official_tests",
                "--base-commit",
                base_commit,
            ],
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
    with open(log, encoding="utf-8", errors="replace") as handle:
        checks = [
            json.loads(line[6:])
            for line in handle.read().split("\n")
            if line.startswith("CHECK ")
        ]
    return checks[-1] if checks else {"status": "unknown", "reason_code": "no_check"}


def persona_checks(session):
    request = os.path.join(LOGS, "checker-input.json")
    with open(request, "w", encoding="utf-8") as handle:
        json.dump(
            {
                "transcript": session["transcript"],
                "disclosed_turns": session["disclosed"],
            },
            handle,
        )
    process = subprocess.run(
        [
            "python3",
            TESTS + "/persona/checker.py",
            "--binding",
            TESTS + "/persona/binding.json",
            "--input",
            request,
        ],
        stdout=subprocess.PIPE,
        universal_newlines=True,
        timeout=3600,
    )
    for line in reversed(process.stdout.splitlines()):
        if line.startswith("{"):
            return json.loads(line)["requirements"]
    raise RuntimeError("the persona checker printed no result")


def main():
    with open(TESTS + "/persona/grading.json", encoding="utf-8") as handle:
        grading = json.load(handle)
    session = load_session(grading["content_sha256"])

    subprocess.check_call(["cp", "-a", REPO, COPY])
    requirements = persona_checks(session) if session else {}
    os.chdir("/")
    shutil.rmtree(REPO)
    subprocess.check_call(["cp", "-a", COPY, REPO])
    official = official_tests(grading["base_commit"])

    native = {"pass": True, "fail": False}.get(official["status"])
    errors = []
    if native is None:
        if official["reason_code"] == "hidden_test_patch_conflict":
            # Upstream scores this profile's edits to official tests as a failure.
            native = False
        else:
            errors.append("original_verifier:" + str(official["reason_code"]))
    states = [item["status"] for item in requirements.values()]
    if "fail" in states:
        persona = False
    else:
        persona = True if states and all(s == "pass" for s in states) else None
        # As upstream, an undecided checker matters only if the tests passed.
        if session and native and persona is None:
            errors.append("checker_unknown")
    if session is None and native is None:
        raise RuntimeError("official tests gave no verdict: %s" % errors)
    details = {"base_task": official, "requirements": requirements}
    return report(decide(native, persona, session, errors), details)


if __name__ == "__main__":
    sys.exit(main())
