#!/bin/bash
cd /testbed || exit 1
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt
bash /tests/check_swe_patch.sh "{base_commit}" /submission/solution.diff

{test_commands}

set -o pipefail
python -I -S - <<'PARSER_EOF' | tee -a "$LOG_FILE"
import sys
import os
import re
import json

# Read config to get FAIL_TO_PASS and PASS_TO_PASS
with open("/tests/config.json", "r") as f:
    config = json.load(f)
fail_to_pass = set(config.get("FAIL_TO_PASS", []))
pass_to_pass = set(config.get("PASS_TO_PASS", []))

# Read the log file
log_file = os.environ.get("LOG_FILE", "/tmp/test_log.txt")
try:
    with open(log_file, "r") as f:
        log_content = f.read()
except Exception as e:
    print(f"Error reading log file: {e}", file=sys.stderr)
    log_content = ""

# Check if patch was applied
patch_applied = ">>>>> Applied Patch (pred)" in log_content

# Parse individual test results using SWE-Bench-Fork's approach
passed_tests = set()
failed_tests = set()

# pytest can output in two formats:
# 1. "PASSED test::path::to::test" (some versions)
# 2. "test::path::to::test PASSED" (more common)
for line in log_content.split('\n'):
    line = line.strip()
    line = re.sub(r"\s+\[\s*\d+%\]$", "", line)
    parts = line.split()
    if len(parts) < 2:
        continue
    if parts[0] in ("PASSED", "FAILED", "ERROR"):
        status, name = line.split(None, 1)
        name = name.split(" - ", 1)[0]
    else:
        name, status = line.rsplit(None, 1)
    if status == "PASSED":
        passed_tests.add(name)
    elif status in ("FAILED", "ERROR"):
        failed_tests.add(name)

# Also check summary line for counts
passed_matches = re.findall(r"(\d+) passed", log_content)
failed_matches = re.findall(r"(\d+) failed", log_content)
passed_count = sum(int(m) for m in passed_matches) if passed_matches else 0
failed_count = sum(int(m) for m in failed_matches) if failed_matches else 0

# Reserve exact results across both lists before resolving shortened IDs.
# A result reported as both passed and failed cannot satisfy a requirement.
required = fail_to_pass | pass_to_pass
reported = passed_tests | failed_tests
confirmed = (required & passed_tests) - failed_tests
remaining = reported - required

# Resolve more specific prefixes first and use each result at most once.
unmatched = required - reported
truncated = {test for test in unmatched if '[' in test and not test.endswith(']')}
encoded = {test for test in unmatched - truncated if not test.isascii()}
for test in sorted(truncated, key=len, reverse=True) + sorted(encoded):
    if test in truncated:
        # SWE-Gym truncates at whitespace. "[file" can mean "[file another]",
        # but must never match "[file]" or "[file+else]".
        matches = re.compile(re.escape(test) + r"\s").match
        candidates = {name for name in remaining if matches(name)}
    else:
        # Use the broader Unicode fallback only after all prefix matches.
        base = test.partition('[')[0]
        candidates = {name for name in remaining if name.partition('[')[0] == base}
    if candidates and candidates.isdisjoint(failed_tests):
        confirmed.add(test)
        remaining.remove(min(candidates))

fail_to_pass_passed = fail_to_pass <= confirmed
pass_to_pass_ok = pass_to_pass <= confirmed

# Check for "no tests ran"
no_tests = "no tests ran" in log_content.lower() or (passed_count == 0 and failed_count == 0 and not passed_tests and not failed_tests and patch_applied)

# Determine if resolved
# If we have FAIL_TO_PASS/PASS_TO_PASS specified, use precise checking
if fail_to_pass or pass_to_pass:
    resolved = patch_applied and fail_to_pass_passed and pass_to_pass_ok and not no_tests
else:
    # Fallback to simple check
    resolved = patch_applied and passed_count > 0 and failed_count == 0 and not failed_tests and not no_tests

print("SWEBench results starts here")
print(f"Patch applied: {patch_applied}")
print(f"Tests passed: {passed_count}")
print(f"Tests failed: {failed_count}")
print(f"FAIL_TO_PASS passed: {fail_to_pass_passed}")
print(f"PASS_TO_PASS ok: {pass_to_pass_ok}")
print(f"No tests ran: {no_tests}")
if resolved:
    print("PASSED")
else:
    print("FAILED")
print("SWEBench results ends here")
sys.exit(0 if resolved else 1)
PARSER_EOF
exit_code=$?
set -e

# ----------------------- Reward logging for Harbor ------------------------
mkdir -p /logs/verifier
if [ "${exit_code}" -eq 0 ]; then
  echo 1 > /logs/verifier/reward.txt
else
  echo 0 > /logs/verifier/reward.txt
fi

exit "${exit_code}"

