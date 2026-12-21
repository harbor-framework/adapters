"""Run one graded Daytona oracle. Only --execute starts a paid job."""

import argparse
import asyncio
import json
import os
import sys
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from .adapter import SCENARIOS, SEED_PAIRS
from .parity import HARBOR_VERSION
from .run_parity import validate_gateway

DAYTONA_VERSION = "2.16.0"
VERIFY = "(/tests/test.sh) > /logs/verifier/test-stdout.txt 2>&1"
READ_KEY = (
    "set +x; if [[ -t 0 ]]; then /usr/bin/stty -echo || exit 127; fi; "
    "IFS= read -r -s -t 120 ANTHROPIC_API_KEY || exit 126; "
    '[[ -n "$ANTHROPIC_API_KEY" ]] || exit 125; export ANTHROPIC_API_KEY; exec </dev/null; '
)


@contextmanager
def verifier_stdin(environment, task: str, job: str, gateway: str, key: str):
    """Keep Harbor's session, timeout and polling. Change only how this verifier receives its key."""
    original = environment._sandbox_exec

    async def execute(self, command, cwd=None, env=None, timeout_sec=None, shell="bash -c", user=None):
        options = {"cwd": cwd, "timeout_sec": timeout_sec, "shell": shell, "user": user}
        if key in command or any(key in str(value) for value in (env or {}).values()):
            raise RuntimeError("Refusing to put the judge credential in command arguments")
        if command != VERIFY and "ANTHROPIC_API_KEY" not in (env or {}):
            return await original(self, command, env=env, **options)

        labels = self._sandbox.labels if self._sandbox else {}
        if (
            command != VERIFY
            or shell != "bash -c"
            or user not in (None, "root", 0, "0")
            or not env
            or env.get("ANTHROPIC_API_KEY") != ""
            or env.get("CLAUDE_CODE_OAUTH_TOKEN")
            or env.get("ANTHROPIC_BASE_URL") != gateway
            or env.get("INFERENCE_BENCH_JUDGE") != "required"
            or labels.get("ib_graded") != job
            or labels.get("harbor.managed") != "true"
            or labels.get("harbor.environment_name") != task
            or "__verifier" not in self.session_id
            or labels.get("harbor.session_id") != self.session_id
        ):
            raise RuntimeError("Refusing to send credentials outside the selected verifier")

        process = self._sandbox.process
        start = process.execute_session_command

        async def start_verifier(session_id, request, timeout=None):
            if key in request.command or READ_KEY + VERIFY not in request.command:
                raise RuntimeError("Unexpected verifier command")
            request.suppress_input_echo = True
            if request.to_dict().get("suppressInputEcho") is not True:
                raise RuntimeError("Daytona does not support hidden input")
            response = await start(session_id, request, timeout=timeout)
            if not response.cmd_id:
                raise RuntimeError("Missing verifier command ID")
            # Give bash time to enter read. Both the SDK session and bash disable echo.
            await asyncio.sleep(1)
            try:
                await process.send_session_command_input(
                    session_id, response.cmd_id, key + "\n", request_timeout=30
                )
            except Exception:  # noqa: BLE001 - never log SDK errors containing the input body
                raise RuntimeError("Verifier credential transport failed") from None
            return response

        public = {k: v for k, v in env.items() if k != "ANTHROPIC_API_KEY"}
        with patch.object(process, "execute_session_command", start_verifier):
            return await original(self, READ_KEY + command, env=public, **options)

    with patch.object(environment, "_sandbox_exec", execute):
        yield


def launch(task: str, job: str) -> None:
    # Remove the key before importing Harbor or resolving task.toml. Never pass it via --ve.
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ.setdefault("HF_TOKEN", "")
    key = os.environ.pop("ANTHROPIC_API_KEY", "")
    if (
        not key
        or not key.isascii()
        or not key.isprintable()
        or len(key) >= 1024
        or os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
    ):
        raise ValueError("Supply a single-line ANTHROPIC_API_KEY and unset CLAUDE_CODE_OAUTH_TOKEN")
    gateway = os.environ.get("ANTHROPIC_BASE_URL", "")
    if gateway:
        validate_gateway(gateway)
    if version("harbor") != HARBOR_VERSION or version("daytona") != DAYTONA_VERSION:
        raise ValueError(f"Use harbor[daytona]=={HARBOR_VERSION} and daytona=={DAYTONA_VERSION}")

    from harbor.cli.main import app
    from harbor.environments.daytona.environment import DaytonaEnvironment

    argv = [
        "harbor",
        "run",
        "-c",
        "src/inferencebench/inferencebench_daytona.yaml",
        "-p",
        "datasets/inferencebench",
        "-i",
        task,
        "--job-name",
        job,
        "--ek",
        "labels=" + json.dumps({"ib_graded": job}, separators=(",", ":")),
        "--ve",
        "INFERENCE_BENCH_JUDGE=required",
        "--yes",
    ]
    with (
        verifier_stdin(DaytonaEnvironment, task, job, gateway, key),
        patch.object(sys, "argv", argv),
    ):
        app()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    tasks = [f"inferencebench-{s}-mistral-7b-{pair.replace(':', '-')}" for s in SCENARIOS for pair in SEED_PAIRS]
    parser.add_argument("task", choices=tasks)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if not args.execute:
        print(f"Plan: one graded Daytona oracle for {args.task}. Add --execute to run.")
        return
    if not (Path("datasets/inferencebench") / args.task / "task.toml").is_file():
        parser.error("Generate the full dataset and run from the adapters root")
    job = "ib-graded-" + uuid4().hex[:12]
    print(f"Running {args.task} in jobs/{job}", flush=True)
    try:
        launch(args.task, job)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
