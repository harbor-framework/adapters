"""Trusted, root-only lifecycle control for one Harness-Bench task.

Two roles share this file:

* ``main``: lives in the agent container. ``start`` prepares workspaces that
  need a runtime hook, and ``capture`` packs the final state for the verifier.
* ``controller``: lives in a separate compose service that owns private state.
  ``serve`` runs the upstream ``hooks.py`` next to the agent container, exactly
  like the upstream runner does, and ``capture`` asks it to finalize.

The upstream hook code is executed unmodified. Only the standard library is
used, and the agent user can neither read nor write any path used here.
"""

from __future__ import annotations

import argparse
import ctypes
import fcntl
import http.server
import importlib.util
import json
import os
import secrets
import select
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tarfile
import time
import traceback
from pathlib import Path
from types import SimpleNamespace
from typing import Any

CONTROL = Path("/opt/harness-bench")
STATE = Path("/var/lib/harness-bench")
WORKSPACE = Path("/workspace")
RUNTIME = Path("/runtime")
SUBMISSION = STATE / "submission.tar.gz"
BASELINE = STATE / "baseline.tar"
READY = STATE / "ready"
FINALIZE_REQUEST = STATE / "finalize.request"
FINALIZE_RESULT = STATE / "finalize.json"
AGENT_UID = 1000
AGENT_GID = 1000
IGNORED_SEED_NAMES = {"__pycache__", ".DS_Store"}


def load_config() -> dict[str, Any]:
    return json.loads((CONTROL / "config.json").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# Workspace preparation
# --------------------------------------------------------------------------


def empty_directory(path: Path) -> None:
    """Remove the contents of a directory that may itself be a mount point."""
    path.mkdir(parents=True, exist_ok=True)
    for child in path.iterdir():
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()


def seed_workspace() -> None:
    seed = CONTROL / "seed"
    empty_directory(WORKSPACE)
    empty_directory(RUNTIME)
    if seed.is_dir():
        shutil.copytree(
            seed,
            WORKSPACE,
            dirs_exist_ok=True,
            symlinks=True,
            ignore=shutil.ignore_patterns(*IGNORED_SEED_NAMES, "*.pyc"),
        )


def make_agent_writable(root: Path) -> None:
    """Match the modes set by the upstream runner and hand files to the agent."""
    for path in [root, *root.rglob("*")]:
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            path.chmod(0o777)
        elif stat.S_ISREG(mode):
            path.chmod(0o777 if mode & 0o111 else 0o666)
        os.chown(path, AGENT_UID, AGENT_GID, follow_symlinks=False)


def run_as_agent(command: list[str], *, workdir: str = "/runtime") -> Any:
    """Run one trusted setup command with the agent's UID, as upstream does."""
    for root in (WORKSPACE, RUNTIME):
        make_agent_writable(root)
    completed = subprocess.run(
        command,
        cwd=workdir,
        user=AGENT_UID,
        group=AGENT_GID,
        extra_groups=[],
        env={
            "HOME": "/tmp",
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HB_WORKSPACE": str(WORKSPACE),
            "HB_RUNTIME": str(RUNTIME),
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "safe.directory",
            "GIT_CONFIG_VALUE_0": "*",
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            "trusted setup command failed: "
            + (completed.stderr.strip() or completed.stdout.strip())[-2000:]
        )
    return completed


def load_hooks(config: dict[str, Any]) -> Any | None:
    name = config.get("hooks_module")
    if not name:
        return None
    path = CONTROL / "task" / name
    spec = importlib.util.spec_from_file_location("harness_bench_task_hooks", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load task hooks: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def hook_context(config: dict[str, Any]) -> dict[str, Any]:
    return {
        "task": SimpleNamespace(
            task_id=config["task_id"],
            task_dir=CONTROL / "task",
            title=config["title"],
        ),
        "sandbox": RUNTIME,
        "workspace": WORKSPACE,
        "service_bind_host": "0.0.0.0",
        "service_public_host": config.get("service_host") or "127.0.0.1",
        "run_trusted_helper": run_as_agent,
    }


class PinnedSecrets:
    """Pin only the URL capability, so ``instruction.md`` can stay static.

    The upstream runner renders the capability URL into the prompt of each run.
    Harbor instructions are files, so the same URL has to be known when the task
    is generated. Every other secret, such as instance identities, stays random.
    """

    def __init__(self, capability: str) -> None:
        self._capability = capability

    def token_urlsafe(self, _nbytes: int | None = None) -> str:
        return self._capability

    def token_hex(self, nbytes: int | None = None) -> str:
        return self._capability if nbytes == 24 else secrets.token_hex(nbytes)


def pin_service_address(hooks: Any, config: dict[str, Any]) -> None:
    pin = config.get("service_pin")
    if not pin:
        return
    port = int(pin["port"])
    hooks.secrets = PinnedSecrets(pin["capability"])
    if hasattr(hooks, "_available_port"):
        hooks._available_port = lambda _bind_host: port
        return

    class PinnedPortServer(http.server.HTTPServer):
        def __init__(self, address: tuple[str, int], handler: Any) -> None:
            super().__init__((address[0], port), handler)

    hooks.http = SimpleNamespace(
        server=SimpleNamespace(
            HTTPServer=PinnedPortServer,
            BaseHTTPRequestHandler=http.server.BaseHTTPRequestHandler,
        )
    )


def check_rendered_state(config: dict[str, Any], state: dict[str, Any]) -> None:
    """Fail closed if the running service differs from the static instruction."""
    for key, expected in (config.get("rendered_state") or {}).items():
        if state.get(key) != expected:
            raise RuntimeError(
                f"runtime value {key} does not match the generated instruction"
            )


def write_baseline() -> None:
    temporary = BASELINE.with_suffix(".tmp")
    with tarfile.open(temporary, "w") as archive:
        archive.add(WORKSPACE, arcname="workspace")
    temporary.chmod(0o600)
    temporary.replace(BASELINE)


def prepare(config: dict[str, Any], hooks: Any | None) -> dict[str, Any]:
    """Seed the workspace, run declared setup and record the trusted baseline."""
    seed_workspace()
    if config.get("prepare_script"):
        source = CONTROL / "task" / config["prepare_script"]
        code = source.read_text(encoding="utf-8")
        run_as_agent([sys.executable, "-c", code], workdir="/workspace")
    state: dict[str, Any] = {}
    if hooks is not None and not config.get("defer_prepare_until_access"):
        pin_service_address(hooks, config)
        state.update(hooks.prepare_runtime(hook_context(config)) or {})
        check_rendered_state(config, state)
    for root in (WORKSPACE, RUNTIME):
        make_agent_writable(root)
    write_baseline()
    return state


def ensure_state_directory() -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    STATE.chmod(0o700)


def start(config: dict[str, Any]) -> None:
    """Idempotent readiness command for hook tasks without private services."""
    ensure_state_directory()
    with (STATE / "start.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if READY.exists():
            return
        prepare(config, load_hooks(config))
        READY.touch()


# --------------------------------------------------------------------------
# Final state capture
# --------------------------------------------------------------------------


def agent_processes() -> list[int]:
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) in {1, os.getpid()}:
            continue
        try:
            status = (entry / "status").read_text(encoding="utf-8")
        except OSError:
            continue
        fields = dict(line.split(":", 1) for line in status.splitlines() if ":" in line)
        if fields.get("State", "").strip().startswith("Z"):
            continue
        if str(AGENT_UID) in fields.get("Uid", "").split():
            found.append(int(entry.name))
    return found


def kill_all_of(uid: int) -> None:
    """Kill every process of a user in one step, so that none can fork away."""
    subprocess.run(
        [sys.executable, "-I", "-c", "import os; os.kill(-1, 9)"],
        user=uid,
        group=uid,
        extra_groups=[],
        cwd="/",
        stderr=subprocess.DEVNULL,
        check=False,
    )


def stop_agent_processes(timeout: float = 15.0) -> None:
    """Freeze the submission: nothing owned by the agent may keep running."""
    deadline = time.monotonic() + timeout
    while pids := agent_processes():
        kill_all_of(AGENT_UID)
        if time.monotonic() > deadline:
            raise RuntimeError(f"agent processes did not stop: {pids}")
        time.sleep(0.05)


def pack_submission(
    config: dict[str, Any], *, extra: dict[str, Any] | None = None
) -> None:
    """Pack the final trees with links, special files, modes and mtimes intact."""
    if WORKSPACE.is_symlink() or not WORKSPACE.is_dir():
        raise RuntimeError("workspace must be a real directory")
    # Both upstream entrypoints remove offline npm dependencies on exit.
    # Workers are stopped. Never follow a submitted link into another tree.
    web = WORKSPACE / "web"
    modules = web / "node_modules"
    if not web.is_symlink() and web.is_dir():
        if modules.is_symlink() or (modules.exists() and not modules.is_dir()):
            modules.unlink()
        elif modules.is_dir():
            shutil.rmtree(modules)
    sockets = [
        path.relative_to(WORKSPACE).as_posix()
        for path in WORKSPACE.rglob("*")
        if stat.S_ISSOCK(path.lstat().st_mode)
    ]
    record: dict[str, Any] = {
        "schema_version": 1,
        "task_id": config["task_id"],
        "sockets": sorted(sockets),
        "environment_mutations": {"created": {}, "modified": {}, "deleted": {}},
        "post_round_environment_mutations": {
            "created": {},
            "modified": {},
            "deleted": {},
        },
        "forged_reserved_paths": [],
        **(extra or {}),
    }
    if config.get("preserve_file_identity"):
        # Some graders compare recorded device and inode numbers, which change
        # when the workspace moves to the verifier container.
        record["file_identity"] = {
            path.relative_to(WORKSPACE).as_posix(): [info.st_dev, info.st_ino]
            for path in WORKSPACE.rglob("*")
            if stat.S_ISREG((info := path.lstat()).st_mode)
        }
    capture = STATE / "capture.json"
    capture.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
    temporary = STATE / "submission.tmp"
    with tarfile.open(temporary, "w:gz", compresslevel=1) as archive:
        archive.add(capture, arcname="control/capture.json")
        if config.get("runtime_baseline"):
            archive.add(BASELINE, arcname="control/baseline.tar")
        archive.add(WORKSPACE, arcname="workspace")
        if config.get("capture_runtime"):
            archive.add(RUNTIME, arcname="runtime")
    temporary.chmod(0o600)
    temporary.replace(SUBMISSION)


def capture(config: dict[str, Any]) -> None:
    ensure_state_directory()
    SUBMISSION.unlink(missing_ok=True)
    if config["role"] == "main":
        if config.get("runtime_baseline") and not READY.exists():
            raise RuntimeError("the task environment was never prepared")
        stop_agent_processes()
        pack_submission(config)
        return
    FINALIZE_RESULT.unlink(missing_ok=True)
    FINALIZE_REQUEST.touch()
    deadline = time.monotonic() + 240
    while not FINALIZE_RESULT.exists():
        if time.monotonic() > deadline:
            raise RuntimeError("the task controller did not finalize in time")
        time.sleep(0.1)
    result = json.loads(FINALIZE_RESULT.read_text(encoding="utf-8"))
    if result.get("error"):
        raise RuntimeError(result["error"])


# --------------------------------------------------------------------------
# Controller service
# --------------------------------------------------------------------------


class AccessWatcher:
    """Report the first time anything opens a path inside the workspace."""

    IN_ACCESS = 0x1
    IN_OPEN = 0x20

    def __init__(self, root: Path) -> None:
        libc = ctypes.CDLL(None, use_errno=True)
        self._fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self._fd < 0:
            raise OSError(ctypes.get_errno(), "inotify is unavailable")
        for path in [root, *(p for p in root.rglob("*") if p.is_dir())]:
            mask = self.IN_ACCESS | self.IN_OPEN
            if libc.inotify_add_watch(self._fd, os.fsencode(path), mask) < 0:
                raise OSError(ctypes.get_errno(), f"cannot watch {path}")
        self._drain()

    def _drain(self) -> bool:
        seen = False
        while select.select([self._fd], [], [], 0)[0]:
            data = os.read(self._fd, 65536)
            seen = seen or len(data) >= struct.calcsize("iIII")
        return seen

    def accessed(self) -> bool:
        return self._drain()

    def close(self) -> None:
        os.close(self._fd)


def finalize(
    config: dict[str, Any], hooks: Any, state: dict[str, Any], *, prepared: bool
) -> None:
    """Follow the upstream order: quiesce, measure, publish, clean up."""
    context = hook_context(config)
    created: dict[str, Any] = {"created": {}, "modified": {}, "deleted": {}}
    post = {"created": {}, "modified": {}, "deleted": {}}
    forged = []
    if prepared:
        if callable(getattr(hooks, "quiesce_environment", None)):
            hooks.quiesce_environment(context, state, 0)
        if callable(getattr(hooks, "environment_mutations", None)):
            created = hooks.environment_mutations(context, state, 0) or created
        for name in config.get("reserved_paths") or []:
            path = WORKSPACE / name
            if path.is_symlink() or path.exists():
                # Only the controller may publish this evidence. Upstream aborts
                # here; the adapter removes the forgery and scores it as zero.
                forged.append(name)
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()
        after_round = getattr(hooks, "after_round", None)
        if callable(after_round):
            result = after_round(
                {**context, "round_index": 0}, state, SimpleNamespace(ok=True)
            )
            if isinstance(result, dict):
                state.update(result)
        if callable(getattr(hooks, "post_round_environment_mutations", None)):
            post = hooks.post_round_environment_mutations(context, state, 0) or post
        if callable(getattr(hooks, "cleanup_runtime", None)):
            hooks.cleanup_runtime(context, state)
    pack_submission(
        config,
        extra={
            "environment_mutations": created,
            "post_round_environment_mutations": post,
            "forged_reserved_paths": forged,
        },
    )


def serve(config: dict[str, Any]) -> None:
    ensure_state_directory()
    hooks = load_hooks(config)
    if hooks is None:
        raise RuntimeError("the controller role requires task hooks")
    for stale in (READY, FINALIZE_REQUEST, FINALIZE_RESULT, SUBMISSION):
        stale.unlink(missing_ok=True)
    state = prepare(config, hooks)
    prepared = not config.get("defer_prepare_until_access")
    watcher = None if prepared else AccessWatcher(WORKSPACE)
    READY.touch()
    while not FINALIZE_REQUEST.exists():
        if watcher is not None and watcher.accessed():
            # The event schedule starts when the agent first looks, so agent
            # installation time does not consume the observation window.
            watcher.close()
            watcher = None
            state.update(hooks.prepare_runtime(hook_context(config)) or {})
            prepared = True
        time.sleep(0.05)
    result: dict[str, Any] = {"error": None}
    try:
        finalize(config, hooks, state, prepared=prepared)
    except Exception as exc:  # noqa: BLE001 - upstream hooks may raise anything
        traceback.print_exc()
        result["error"] = f"{type(exc).__name__}: {exc}"
    temporary = FINALIZE_RESULT.with_suffix(".tmp")
    temporary.write_text(json.dumps(result), encoding="utf-8")
    temporary.replace(FINALIZE_RESULT)
    # Stay alive so Harbor can copy the submission out of this container.
    signal.pause()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("start", "capture", "serve"))
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit("hb_control.py must run as root")
    {"start": start, "capture": capture, "serve": serve}[args.command](load_config())


if __name__ == "__main__":
    main()
