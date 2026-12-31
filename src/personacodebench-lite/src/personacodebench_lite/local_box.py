"""Run upstream's DeepSWE sandbox operations in the current container.

Upstream starts a fresh container for every check. A Harbor container cannot do
that, so each check gets a restored copy of the original repository instead.
Copied into ``tests/`` and ``solution/``. Standard library only.
"""

import os
import shutil
import subprocess
from pathlib import Path

APP = Path("/app")
PRISTINE = Path("/opt/pcb-pristine-app")
TESTS = Path("/tests")
LOGS = Path("/logs/verifier")


def child_env():
    """The image's own environment, without the API key or the judge settings."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("PCB_", "UV_", "PERSONACODEBENCH_", "JUDGE_", "DS_"))
        and not key.startswith(("AGENT_", "SIMULATOR_"))
    }
    env["PATH"] = os.environ.get("PCB_IMAGE_PATH", os.environ["PATH"])
    return env


def _empty(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for path in directory.iterdir():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def docker(*args, timeout=300, data=None, check=True):
    """Stand in for upstream's docker helper, which runs ``docker exec`` and ``cp``."""
    args = [str(arg) for arg in args]
    if args[0] == "cp":
        shutil.copytree(args[1].split(":", 1)[1], args[2], symlinks=True)
        return {"code": 0, "output": "", "seconds": 0}
    if args[0] != "exec":
        raise ValueError(f"unsupported docker operation: {args[0]}")
    index, cwd = 1, "/"
    while args[index].startswith("-"):
        if args[index] == "-w":
            cwd = args[index + 1]
            index += 1
        elif args[index] != "-i":
            raise ValueError(f"unsupported docker exec option: {args[index]}")
        index += 1
    try:
        process = subprocess.run(
            args[index + 1 :],
            cwd=cwd,
            env=child_env(),
            input=data if data is not None else b"",
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
        )
        result = {
            "code": process.returncode,
            "output": process.stdout.decode(errors="replace"),
            "seconds": 0,
        }
    except subprocess.TimeoutExpired:
        result = {"code": 124, "output": "Command timed out.", "seconds": timeout}
    if check and result["code"]:
        raise RuntimeError(f"operation failed: {result['output'][-1800:]}")
    return result


def install(sandbox, users=(), restore=True):
    """Replace upstream's container class in ``sandbox`` and in modules using it."""

    class LocalBox(sandbox.Box):
        def __init__(self, verifier_tests=None, *, image=None):
            self.name = "local"
            self.official = verifier_tests is not None
            if restore:
                if not PRISTINE.exists():
                    shutil.copytree(APP, PRISTINE, symlinks=True)
                _empty(APP)
                subprocess.run(
                    ["cp", "-a", f"{PRISTINE}/.", str(APP)], check=True, timeout=600
                )
                _empty(Path("/deliverables"))
            if self.official:
                # The official script expects its own files in /tests.
                _empty(TESTS)
                shutil.copytree(verifier_tests, TESTS, dirs_exist_ok=True)
                LOGS.mkdir(parents=True, exist_ok=True)
                self.kept = {path.name for path in LOGS.iterdir()}

        def close(self):
            if not self.official:
                return
            # Harbor would read the official reward file as the task's reward.
            for path in LOGS.iterdir():
                if path.name in self.kept:
                    continue
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()

    sandbox.docker = docker
    sandbox.Box = LocalBox
    for module in users:
        module.Box = LocalBox
    return LocalBox
