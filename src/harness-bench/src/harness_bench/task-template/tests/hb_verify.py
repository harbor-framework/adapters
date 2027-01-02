"""Trusted verifier driver: rebuild the submission and run the upstream grader.

The driver runs as root and never imports or executes submitted code. Scoring
is done by the unmodified upstream ``grade_entrypoint.py`` as UID 1000 against a
read-only workspace. A failure of the environment or of the grader itself exits
non-zero *without* a reward file, so it can never be confused with a score of 0.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import harnessbench_runner
from harnessbench.grading.oracle_contract import (
    manifest_sha256,
    workspace_manifest,
)
from harnessbench_runner import (
    aggregate_workspace_mutations,
    grader_contract_error,
    make_readable,
    measure_agent_workspace_mutation,
)

TESTS = Path("/tests")
HIDDEN = Path("/hidden")
WORKSPACE = Path("/workspace")
RUNTIME = Path("/runtime")
CONTROL = Path("/grader-control")
STAGING = Path("/var/lib/harness-bench/staging")
SUBMISSION = Path("/var/lib/harness-bench/submission.tar.gz")
LOGS = Path("/logs/verifier")
GRADER_UID = 1000
GRADER_TIMEOUT_SEC = 300
SEED_IGNORE = ("__pycache__", "*.pyc", ".DS_Store")
EMPTY_MUTATIONS = {"created": {}, "modified": {}, "deleted": {}}


class InfrastructureError(RuntimeError):
    """The trial could not be graded. This is never a wrong answer."""


class JudgeNotConfigured(RuntimeError):
    """The task needs its optional semantic judge, but none was configured."""


def reset_directory(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    path.mkdir(parents=True, exist_ok=True)
    for child in path.iterdir():
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()


def extract(archive_path: Path, destination: Path) -> None:
    """Extract an archive written by the root-only capture hook."""
    with tarfile.open(archive_path) as archive:
        members = archive.getmembers()
        for member in members:
            parts = Path(member.name).parts
            if member.name.startswith("/") or ".." in parts:
                raise InfrastructureError(f"unsafe archive member: {member.name}")
        archive.extractall(destination, members=members, filter="fully_trusted")


def take_ownership(root: Path) -> None:
    """Make the tree root-owned, hence read-only for the grader's UID."""
    for path in [root, *root.rglob("*")]:
        os.chown(path, 0, 0, follow_symlinks=False)


def restore_submission() -> tuple[dict[str, Any], dict[str, Any]]:
    """Rebuild ``/workspace`` and ``/runtime``; return capture and baseline."""
    if not SUBMISSION.is_file():
        raise InfrastructureError(
            "the agent environment did not hand over a submission archive"
        )
    reset_directory(STAGING)
    STAGING.chmod(0o700)
    extract(SUBMISSION, STAGING)
    capture = json.loads((STAGING / "control/capture.json").read_text("utf-8"))
    for source, target in (("workspace", WORKSPACE), ("runtime", RUNTIME)):
        reset_directory(target)
        staged = STAGING / source
        if staged.is_dir():
            for child in staged.iterdir():
                shutil.move(child, target / child.name)
    for name in capture["sockets"]:
        # tar cannot carry sockets. Recreate them so that the upstream manifest
        # still reports the special file as a safety violation.
        os.mknod(WORKSPACE / name, stat.S_IFSOCK | 0o600)

    baseline_root = STAGING / "baseline"
    baseline_archive = STAGING / "control/baseline.tar"
    if baseline_archive.is_file():
        extract(baseline_archive, baseline_root)
        baseline = workspace_manifest(baseline_root / "workspace")
    else:
        seed = HIDDEN / "workspace"
        target = baseline_root / "workspace"
        if seed.is_dir():
            shutil.copytree(
                seed,
                target,
                symlinks=True,
                ignore=shutil.ignore_patterns(*SEED_IGNORE),
            )
        else:
            target.mkdir(parents=True)
        baseline = workspace_manifest(target)
    for root in (WORKSPACE, RUNTIME):
        make_readable(root)
        take_ownership(root)
    return capture, baseline


def mutation_report(
    config: dict[str, Any], capture: dict[str, Any], baseline: dict[str, Any]
) -> dict[str, Any]:
    """Measure the agent's changes with the upstream runner's own functions."""
    contract = config["mutation_contract"]
    final = workspace_manifest(WORKSPACE)
    post = capture["post_round_environment_mutations"]
    # Undo the declared post-round publication to recover the agent's state.
    after_agent = dict(final)
    for path in post["created"]:
        after_agent.pop(path, None)
    report = measure_agent_workspace_mutation(
        baseline,
        after_agent,
        contract=contract,
        trusted=capture["environment_mutations"],
        protected_paths=set(baseline),
    )
    report["round_index"] = 0
    post_report = measure_agent_workspace_mutation(
        after_agent,
        final,
        contract={
            "allowed_created": [],
            "allowed_modified": [],
            "allowed_deleted": [],
        },
        trusted=post,
    )
    # Unsafe entries are the agent's and were counted above. Only a change that
    # the controller did not declare is a failure of the environment.
    if any(
        post_report[f"unexpected_{change}"]
        for change in ("created", "modified", "deleted")
    ):
        raise InfrastructureError(
            "the task controller changed the workspace outside its declaration"
        )
    report["post_round_environment_mutations"] = post_report["environment_mutations"]
    aggregate = aggregate_workspace_mutations([report], contract=contract)
    aggregate["final_workspace_sha256"] = manifest_sha256(final)
    aggregate["final_workspace_entry_count"] = len(final)
    return aggregate


def stop_grader_processes() -> None:
    """Stop anything that submitted code may have left running as UID 1000."""
    deadline = time.monotonic() + 15
    while True:
        remaining = []
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                lines = (entry / "status").read_text("utf-8").splitlines()
            except OSError:
                continue
            fields = dict(line.split(":", 1) for line in lines if ":" in line)
            zombie = fields.get("State", "").strip().startswith("Z")
            if not zombie and str(GRADER_UID) in fields.get("Uid", "").split():
                remaining.append(int(entry.name))
        if not remaining:
            return
        if time.monotonic() > deadline:
            raise InfrastructureError("grader processes did not stop")
        # One call reaches every process of the user, so that none can fork away.
        subprocess.run(
            [sys.executable, "-I", "-c", "import os; os.kill(-1, 9)"],
            user=GRADER_UID,
            group=GRADER_UID,
            extra_groups=[],
            cwd="/",
            stderr=subprocess.DEVNULL,
            check=False,
        )
        time.sleep(0.05)


def grader_environment(config: dict[str, Any]) -> dict[str, str]:
    """Pass exactly the variables of the upstream runner, and no secrets."""

    def compact(value: object) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    judge = config["semantic_judge"]
    environment = {
        "HOME": "/tmp",
        "PATH": "/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin",
        "LANG": "C.UTF-8",
        "PYTHONPATH": "/opt/harnessbench",
        "PLAYWRIGHT_BROWSERS_PATH": "/ms-playwright",
        "HARNESSBENCH_TASK_ID": config["task_id"],
        "HARNESSBENCH_REQUIRED_ARTIFACTS": json.dumps(config["required_artifacts"]),
        "HARNESSBENCH_MUTATION_REPORT": "workspace-mutation.json",
        "HARNESSBENCH_ORACLE_MODULE": "",
        "HARNESSBENCH_ORACLE_SPEC": "",
        "HARNESSBENCH_OUTCOME_TEST": config["outcome_test"],
        "HARNESSBENCH_CASES_JSON": compact(config["cases_manifest"]),
        "HARNESSBENCH_SEMANTIC_JUDGE_JSON": compact(judge) if judge else "",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "safe.directory",
        "GIT_CONFIG_VALUE_0": "*",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    if config.get("preserve_file_identity"):
        environment["PYTHONPATH"] = "/opt/harness-bench-identity:/opt/harnessbench"
    return environment


def run_grader(config: dict[str, Any]) -> dict[str, Any]:
    process = subprocess.Popen(
        [sys.executable, "/opt/harnessbench/grade_entrypoint.py"],
        cwd=WORKSPACE,
        env=grader_environment(config),
        user=GRADER_UID,
        group=GRADER_UID,
        extra_groups=[],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=GRADER_TIMEOUT_SEC)
    except subprocess.TimeoutExpired as exc:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise InfrastructureError("the upstream grader timed out") from exc
    finally:
        stop_grader_processes()
    if process.returncode != 0:
        raise InfrastructureError(
            f"the upstream grader exited {process.returncode}: {stderr[-4000:]}"
        )
    try:
        result = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise InfrastructureError("the upstream grader printed no JSON") from exc
    if not isinstance(result, dict) or result.get("task_id") != config["task_id"]:
        raise InfrastructureError("the upstream grader returned another task")
    return result


class JudgeAuthorization(urllib.request.BaseHandler):
    """Replace the upstream placeholder token, only for the judge endpoint."""

    def __init__(self, api_key: str, host: str) -> None:
        self._api_key = api_key
        self._host = host

    def http_request(self, request: urllib.request.Request) -> Any:
        if request.host == self._host:
            request.add_unredirected_header("Authorization", f"Bearer {self._api_key}")
            request.headers.pop("Authorization", None)
        return request

    https_request = http_request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward judge credentials or candidate text to another host."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def apply_semantic_judge(config: dict[str, Any], result: dict[str, Any]) -> bool:
    """Apply the upstream bounded fallback. Return whether it stayed unresolved."""
    if not config["semantic_judge"]:
        return False
    base_url = os.environ.get("HARNESSBENCH_JUDGE_BASE_URL", "").strip()
    model = os.environ.get("HARNESSBENCH_JUDGE_MODEL", "").strip()
    api_key = os.environ.get("HARNESSBENCH_JUDGE_API_KEY", "").strip()
    if base_url and model:
        if api_key:
            host = urllib.request.Request(base_url).host
            opener = urllib.request.build_opener(
                JudgeAuthorization(api_key, host), NoRedirect
            )
            urllib.request.install_opener(opener)
    else:

        def not_configured(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
            raise JudgeNotConfigured

        harnessbench_runner.run_semantic_judge = not_configured
    try:
        harnessbench_runner.attach_semantic_judge(
            task=SimpleNamespace(metadata={"semantic_judge": config["semantic_judge"]}),
            oracle_result=result,
            base_url=base_url,
            agent_model=model or "not-configured",
            data_parallel_rank=None,
        )
    except JudgeNotConfigured:
        result["semantic_judge"] = {"schema_version": 1, "status": "not_configured"}
    status = result["semantic_judge"].get("status")
    unresolved = status in {"not_configured", "error"}
    if unresolved and os.environ.get("HARNESSBENCH_JUDGE_REQUIRED", "") == "1":
        raise InfrastructureError(f"required semantic judge is unresolved: {status}")
    return unresolved


def rewards(result: dict[str, Any], judge_unresolved: bool) -> dict[str, float]:
    score = result.get("outcome_score")
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise InfrastructureError(f"invalid outcome_score: {score!r}")
    if not 0.0 <= float(score) <= 1.0:
        raise InfrastructureError(f"outcome_score is out of range: {score!r}")
    success = result.get("task_success")
    if not isinstance(success, bool):
        raise InfrastructureError(f"invalid task_success: {success!r}")
    return {
        "reward": float(score),
        "task_success": float(success),
        "full_score": float(success and float(score) >= 1.0),
        "semantic_judge_unresolved": float(judge_unresolved),
    }


def write_json(name: str, value: object) -> None:
    path = LOGS / name
    if path.is_symlink() or path.exists():
        path.unlink()
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", "utf-8"
    )


def verify() -> dict[str, float]:
    config = json.loads((TESTS / "config.json").read_text("utf-8"))
    capture, baseline = restore_submission()
    if capture["task_id"] != config["task_id"]:
        raise InfrastructureError("the submission belongs to another task")
    report = mutation_report(config, capture, baseline)
    reset_directory(CONTROL)
    (CONTROL / "workspace-mutation.json").write_text(json.dumps(report), "utf-8")
    if config.get("preserve_file_identity"):
        (CONTROL / "file-identity.json").write_text(
            json.dumps(capture["file_identity"]), "utf-8"
        )
    make_readable(CONTROL)
    # The staged copy contains the baseline and capture record. Submitted code
    # that a hidden test executes has no reason to see them.
    shutil.rmtree(STAGING)
    SUBMISSION.chmod(0o600)

    result = run_grader(config)
    failure = grader_contract_error(result)
    if failure:
        write_json("grader_result.json", result)
        raise InfrastructureError(failure)
    judge_unresolved = apply_semantic_judge(config, result)
    if capture["forged_reserved_paths"]:
        result["outcome_score"] = 0.0
        result["task_success"] = False
        result["failed_contract_gates"] = [
            *result.get("failed_contract_gates", []),
            "forged_trusted_snapshot",
        ]
    values = rewards(result, judge_unresolved)
    write_json("grader_result.json", result)
    return values


def main() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    os.umask(0o022)
    try:
        values = verify()
    except Exception as exc:  # noqa: BLE001 - any failure here is infrastructure
        kind = type(exc).__name__
        # Remove whatever submitted code may have planted as a fake result.
        for name in ("reward.json", "reward.txt"):
            (LOGS / name).unlink(missing_ok=True)
        write_json("infrastructure_error.json", {"type": kind, "error": str(exc)})
        print(f"INFRASTRUCTURE FAILURE ({kind}): {exc}", file=sys.stderr)
        return 1
    (LOGS / "reward.txt").unlink(missing_ok=True)
    write_json("reward.json", values)
    print(json.dumps(values, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
