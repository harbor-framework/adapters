"""Supplementary Docker grader control; this is not a Harbor trial."""

import argparse
import json
import os
import subprocess
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    answer, logs = out / "answer.txt", out / "verifier"
    row = json.loads((args.task / "tests/record.json").read_text())
    answer.write_text("Answer: " + row["answer_letter"] + "\n")
    logs.mkdir(exist_ok=True)
    logs.chmod(0o777)
    image = "supergpqa-nonroot-control:20261225"
    with (out / "docker-build.log").open("w") as stream:
        subprocess.run(
            ["docker", "build", "-t", image, str(args.task / "tests")],
            check=True,
            stdout=stream,
            stderr=subprocess.STDOUT,
        )
    answer.chmod(0)
    try:
        mode = answer.stat().st_mode & 0o777
        code = (
            "import os,json,subprocess,sys; "
            'print(json.dumps({"uid":os.getuid(),"gid":os.getgid()}),flush=True); '
            'sys.exit(subprocess.call(["python3","/tests/grade.py"]))'
        )
        command = [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--user",
            "65534:65534",
            "--cap-drop",
            "ALL",
            "-v",
            str(answer) + ":/app/answer.txt:ro",
            "-v",
            str(logs) + ":/logs/verifier",
            image,
            "python3",
            "-c",
            code,
        ]
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=60, check=False
        )
        (out / "stdout.log").write_text(result.stdout)
        (out / "stderr.log").write_text(result.stderr)
        uid = json.loads(result.stdout.splitlines()[0])
        assert uid["uid"] == 65534 and mode == 0
        graded = json.loads((logs / "result.json").read_text())
        assert (
            result.returncode == 1
            and graded["reward"] == 0
            and graded["status"] == "unreadable_answer"
        )
        audit = {
            "kind": "supplementary_direct_docker_grader_control_not_harbor_trial",
            "uid": uid["uid"],
            "gid": uid["gid"],
            "input_mode": "000",
            "reward": 0,
            "status": graded["status"],
            "exit_code": result.returncode,
            "model_calls": 0,
            "command": command,
        }
        (out / "audit.json").write_text(json.dumps(audit, indent=2) + "\n")
        print(json.dumps(audit), flush=True)
    finally:
        # Make the source readable for evidence export; the script recreates mode 000.
        os.chmod(answer, 0o644)


if __name__ == "__main__":
    main()
