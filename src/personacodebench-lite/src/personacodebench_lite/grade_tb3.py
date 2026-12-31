"""Grade a ``terminal-bench-3`` task: official tests, then the persona checker.

Runs in the task's own verifier image. As upstream, the persona checker sees the
collected files in a fresh copy of the main image, without network access. That
copy is the ``runtime`` service in ``docker-compose.yaml``, reached through a
shared volume.
"""

import json
import os
import shutil
import subprocess
import sys
import time

from outcome import LOGS, decide, load_session, report

TESTS = "/tests"
EXCHANGE = "/pcb-exchange"
RESULT = "PERSONA_CHECK_RESULT="
# Upstream stops the checker after 250 s. The rest covers copying files.
CHECK_SEC = 400


def copy_artifacts(paths):
    """Copy the collected files before the official tests can change them."""
    for path in paths:
        source = path.rstrip("/")
        target = EXCHANGE + "/files" + source
        if not os.path.lexists(source):
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.isdir(source) and not os.path.islink(source):
            shutil.copytree(source, target, symlinks=True, dirs_exist_ok=True)
        else:
            shutil.copy2(source, target, follow_symlinks=False)


def official_tests(timeout):
    """Run the unchanged test script and read the reward it writes."""
    names = [os.path.join(LOGS, name) for name in ("reward.txt", "reward.json")]
    with open(os.path.join(LOGS, "official.log"), "w") as log:
        code = subprocess.run(
            ["bash", TESTS + "/official.sh"],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        ).returncode
    try:
        with open(names[0]) as handle:
            reward = float(handle.read())
    except (OSError, ValueError) as error:
        raise RuntimeError("the official tests wrote no reward: %s" % error)
    finally:
        # Only the combined result may be reported.
        for name in names:
            if os.path.exists(name):
                os.remove(name)
    return reward >= 1, {"official_reward": reward, "exit_code": code}


def persona_check(expected):
    """Ask the ``runtime`` service to run the checker and read its answer."""
    open(EXCHANGE + "/start", "w").close()
    deadline = time.monotonic() + CHECK_SEC
    while not os.path.exists(EXCHANGE + "/done"):
        if time.monotonic() > deadline:
            raise RuntimeError("the persona checker did not finish")
        time.sleep(0.5)
    with open(EXCHANGE + "/output.txt", encoding="utf-8", errors="replace") as handle:
        output = handle.read()
    shutil.copy2(EXCHANGE + "/output.txt", os.path.join(LOGS, "persona-check.log"))
    lines = [line for line in output.splitlines() if line.startswith(RESULT)]
    if len(lines) != 1:
        raise RuntimeError("the persona checker gave no result: " + output[-1500:])
    checks = json.loads(lines[0][len(RESULT) :])
    if set(checks) != set(expected):
        raise RuntimeError("the persona checker covered other requirements")
    return checks


def main():
    with open(TESTS + "/persona/grading.json", encoding="utf-8") as handle:
        grading = json.load(handle)
    session = load_session(grading["content_sha256"])
    details, errors = {}, []
    if session:
        copy_artifacts(grading["artifacts"])
    try:
        native, details["base_task"] = official_tests(grading["test_timeout_sec"])
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        native, details["base_task"] = None, {"error": str(error)}
        errors.append("official_tests_unknown")
    persona = None
    if session:
        try:
            checks = persona_check(grading["requirement_ids"])
        except (RuntimeError, OSError, ValueError) as error:
            details["persona_check_error"] = str(error)
            errors.append("persona_check_unknown")
        else:
            details["requirements"] = checks
            statuses = [check["status"] for check in checks.values()]
            missing = set(checks) - set(session["disclosed"])
            if "fail" in statuses:
                persona = False
            elif missing or any(status != "pass" for status in statuses):
                details["not_disclosed"] = sorted(missing)
                errors.append("persona_check_unknown")
            else:
                persona = True
    if native is False or persona is False:
        # Upstream: a proven failure counts even if the other grade is unknown.
        errors = []
    return report(decide(native, persona, session, errors), details)


if __name__ == "__main__":
    sys.exit(main())
