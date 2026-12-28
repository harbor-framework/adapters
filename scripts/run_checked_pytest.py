"""Require evidence of completed tests for adapters that grade on pytest exit 0."""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree


def main(required, command):
    with TemporaryDirectory() as directory:
        report = Path(directory) / "results.xml"
        status = subprocess.run([*command, f"--junitxml={report}"]).returncode
        if status:
            return status
        # A zero exit during collection or inside the submission leaves no report.
        if not report.is_file():
            sys.exit("pytest exited without completing a test report")
        cases = ElementTree.parse(report).iter("testcase")
        passed = set()
        for case in cases:
            if case.find("failure") is not None or case.find("error") is not None:
                sys.exit("pytest reported failed tests")
            if case.get("name") and case.find("skipped") is None:
                passed.add(case.get("name"))
        if not passed or (required != "-" and required not in passed):
            sys.exit("Missing required passing test")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
