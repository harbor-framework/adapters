#!/usr/bin/env python3
"""Compare the original grader with the generated Harbor verifier.

Every submission is graded twice: by the unmodified upstream grader image, with
the upstream runner's docker flags, and by the verifier image that was built
from the generated task. Submissions are either synthetic (``--modes``) or the
archives captured by real Harbor trials (``--jobs``). Nothing calls a model.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import uuid
from pathlib import Path
from typing import Any

import yaml

SCRIPTS = Path(__file__).resolve().parent
MODES = (
    "reference",
    "partial",
    "untouched",
    "empty",
    "malformed",
    "unsafe",
    "npm-leftover",
)
EMPTY = {"created": {}, "modified": {}, "deleted": {}}


# Where Harbor stores the archive of the capture hook, below ``artifacts``.
SUBMISSION = "var/lib/harness-bench/submission.tar.gz"


def docker(*arguments: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        ["docker", *arguments], capture_output=True, text=True, check=False
    )
    if check and completed.returncode != 0:
        raise RuntimeError(f"docker {arguments[0]}: {completed.stderr[-1500:]}")
    return completed


# --------------------------------------------------------------------------
# Submissions
# --------------------------------------------------------------------------


def synthesize(upstream_task: Path, mode: str, target: Path) -> None:
    """Write one synthetic submission archive in the capture format."""
    metadata = yaml.safe_load((upstream_task / "task.yaml").read_text("utf-8"))
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")
    artifacts = [str(item).rstrip("/") for item in metadata["required_artifacts"] or []]
    with tempfile.TemporaryDirectory() as temporary:
        workspace = Path(temporary) / "workspace"
        workspace.mkdir()
        if mode != "empty" and (upstream_task / "workspace").is_dir():
            shutil.copytree(
                upstream_task / "workspace",
                workspace,
                dirs_exist_ok=True,
                ignore=ignore,
            )
        if mode in {"reference", "partial", "unsafe"}:
            reference = upstream_task / "tests/reference"
            for source in sorted(reference.rglob("*")):
                if source.is_file() and source.suffix != ".pyc":
                    path = workspace / source.relative_to(reference)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, path)
        if mode == "partial":
            # Keep the first half of the deliverables.
            for name in artifacts[(len(artifacts) + 1) // 2 :]:
                path = workspace / name
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink(missing_ok=True)
        elif mode == "malformed":
            for name in artifacts:
                path = workspace / name
                if any(other.startswith(name + "/") for other in artifacts):
                    continue
                if path.is_dir():
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"\x00not-valid-json,csv,markdown,or-code\xff")
        elif mode == "unsafe":
            (workspace / "outside-link").symlink_to("/etc/passwd")
        capture = {
            "schema_version": 1,
            "task_id": upstream_task.name,
            "sockets": [],
            "environment_mutations": EMPTY,
            "post_round_environment_mutations": EMPTY,
            "forged_reserved_paths": [],
        }
        payload = json.dumps(capture).encode()
        with tarfile.open(target, "w:gz") as archive:
            info = tarfile.TarInfo("control/capture.json")
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
            archive.add(workspace, arcname="workspace")


# --------------------------------------------------------------------------
# The two graders
# --------------------------------------------------------------------------


def capture_npm(
    control: Path, entrypoint: Path, original: Path, target: Path, image: str
) -> None:
    """Exercise the generated capture code with an npm-style .bin link."""
    name = f"hb-npm-{uuid.uuid4().hex}"
    docker(
        "run",
        "--detach",
        "--name",
        name,
        "--network",
        "none",
        "--user",
        "0:0",
        "--mount",
        f"type=bind,src={control},dst=/opt/harness-bench,readonly",
        "--mount",
        f"type=bind,src={entrypoint},dst=/entrypoint.sh,readonly",
        image,
        "sleep",
        "infinity",
    )
    try:
        # Start from the same reference and npm link on both arms. Run the
        # actual upstream exit path, stubbing only the external Codex binary.
        docker("cp", str(original), f"{name}:/clean.tar.gz")
        docker(
            "exec",
            name,
            "bash",
            "-euc",
            """
            mkdir -p /var/lib/harness-bench /original /stub
            cd /original
            tar xzf /clean.tar.gz
            mkdir -p workspace/web/node_modules/.bin
            ln -s ../vite/bin/vite.js workspace/web/node_modules/.bin/vite
            mkdir -p /workspace
            test -z "$(ls -A /workspace)"
            cp -a workspace/. /workspace/
            printf '%s\\n' '#!/bin/sh' 'cat >/dev/null' 'exit 0' >/stub/codex
            chmod +x /stub/codex
            PATH=/stub:$PATH HARNESSBENCH_PROMPT=/dev/null HARNESSBENCH_CONFIG=/dev/null \
              HARNESSBENCH_WORKSPACE=/original/workspace HARNESSBENCH_STATE=/tmp/state \
              HARNESSBENCH_TRACE=/tmp/trace bash /entrypoint.sh
            test ! -e workspace/web/node_modules
            tar czf /original.tar.gz control workspace
            cd /opt/harness-bench
            python3 -B -c 'import hb_control as h; h.pack_submission(h.load_config())'
            test ! -e /workspace/web/node_modules
        """,
        )
        docker("cp", f"{name}:/original.tar.gz", str(original))
        docker("cp", f"{name}:/{SUBMISSION}", str(target))
    finally:
        docker("rm", "--force", name, check=False)


def grade_original(
    source: Path, relative: str, submission: Path, image: str
) -> dict[str, Any]:
    """Reproduce ``run_grader`` of the upstream runner on a Docker volume."""
    metadata = yaml.safe_load((source / relative / "task.yaml").read_text("utf-8"))
    cases = yaml.safe_load(
        (source / relative / metadata["cases_file"]).read_text("utf-8")
    )
    judge = metadata.get("semantic_judge")
    volume = f"hb-compare-{uuid.uuid4().hex}"
    docker("volume", "create", volume)
    try:
        docker(
            "run", "--rm", "--network", "none", "--user", "0:0",
            "--env", "PYTHONDONTWRITEBYTECODE=1",
            "--mount", f"type=volume,src={volume},dst=/stage",
            "--mount", f"type=bind,src={source},dst=/upstream,readonly",
            "--mount", f"type=bind,src={submission},dst=/submission.tar.gz,readonly",
            "--mount", f"type=bind,src={SCRIPTS / 'original_grade.py'},dst=/stage.py,readonly",
            "--entrypoint", "python3", image, "/stage.py", relative,
        )  # fmt: skip
        environment = {
            "HARNESSBENCH_TASK_ID": metadata["task_id"],
            "HARNESSBENCH_REQUIRED_ARTIFACTS": json.dumps(
                metadata.get("required_artifacts", [])
            ),
            "HARNESSBENCH_MUTATION_REPORT": "workspace-mutation.json",
            "HARNESSBENCH_ORACLE_MODULE": "",
            "HARNESSBENCH_ORACLE_SPEC": "",
            "HARNESSBENCH_OUTCOME_TEST": metadata["outcome_test"],
            "HARNESSBENCH_CASES_JSON": json.dumps(cases, ensure_ascii=False),
            "HARNESSBENCH_SEMANTIC_JUDGE_JSON": (
                json.dumps(judge, ensure_ascii=False) if judge else ""
            ),
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "safe.directory",
            "GIT_CONFIG_VALUE_0": "*",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        completed = docker(
            "run", "--rm", "--network", "none", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "--pids-limit", "128", "--memory", "512m", "--cpus", "1",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m", "--user", "1000:1000",
            "--mount", f"type=volume,src={volume},dst=/workspace,volume-subpath=workspace,readonly",
            "--mount", f"type=volume,src={volume},dst=/runtime,volume-subpath=runtime,readonly",
            "--mount", f"type=volume,src={volume},dst=/grader-control,volume-subpath=control,readonly",
            "--mount", f"type=bind,src={source / relative},dst=/hidden,readonly",
            *[item for pair in environment.items() for item in ("--env", "=".join(pair))],
            image,
            check=False,
        )  # fmt: skip
    finally:
        docker("volume", "rm", "--force", volume, check=False)
    if completed.returncode != 0:
        return {"infrastructure_error": completed.stderr[-1000:]}
    return json.loads(completed.stdout)


def grade_harbor(image: str, submission: Path) -> dict[str, Any]:
    """Run the generated verifier exactly as Harbor does: upload, then test.sh."""
    name = f"hb-compare-{uuid.uuid4().hex}"
    docker("run", "--detach", "--name", name, "--network", "none", "--user", "0:0",
           "--cpus", "2", "--memory", "2g", image, "sleep", "infinity")  # fmt: skip
    try:
        docker("exec", name, "mkdir", "-p", "/logs/verifier")
        docker(
            "cp", str(submission), f"{name}:/var/lib/harness-bench/submission.tar.gz"
        )
        docker("exec", name, "/tests/test.sh", check=False)
        reward = docker("exec", name, "cat", "/logs/verifier/reward.json", check=False)
        if reward.returncode != 0:
            error = docker(
                "exec", name, "cat", "/logs/verifier/infrastructure_error.json",
                check=False,
            )  # fmt: skip
            return {"infrastructure_error": error.stdout[-1000:]}
        result = docker("exec", name, "cat", "/logs/verifier/grader_result.json")
        return {**json.loads(result.stdout), "rewards": json.loads(reward.stdout)}
    finally:
        docker("rm", "--force", name, check=False)


# --------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------


def summarize(result: dict[str, Any]) -> dict[str, Any]:
    if "infrastructure_error" in result or result.get("oracle_contract_failure"):
        return {"infrastructure_error": True}
    return {
        "outcome_score": result["outcome_score"],
        "task_success": result["task_success"],
        "failed_gates": sorted(result.get("failed_gates") or []),
        "failed_core_cases": sorted(result.get("failed_core_cases") or []),
        "failed_contract_gates": sorted(result.get("failed_contract_gates") or []),
        "checks": {
            str(check["id"]): [bool(check["pass"]), check.get("weight")]
            for check in result["checks"]
        },
    }


def grader_error(result: dict[str, Any]) -> str | None:
    if "infrastructure_error" in result:
        return result["infrastructure_error"] or "infrastructure_error"
    if result.get("oracle_contract_failure"):
        return result.get("error") or "oracle_contract_failure"
    return result.get("error")


def compare(original: dict[str, Any], harbor: dict[str, Any]) -> dict[str, Any]:
    left, right = summarize(original), summarize(harbor)
    differences = {
        key: {"original": left.get(key), "harbor": right.get(key)}
        for key in sorted(left.keys() | right.keys())
        if left.get(key) != right.get(key)
    }
    return {
        "match": not differences and "infrastructure_error" not in left,
        "original": left,
        "harbor": right,
        "differences": differences,
        "original_error": grader_error(original),
        "harbor_error": grader_error(harbor),
    }


def build_verifier(task: Path) -> str:
    image = f"hb-compare-verifier:{task.name}"
    docker("build", "--quiet", "--tag", image, str(task / "tests"))
    return image


def job_submissions(jobs: list[Path], names: set[str]) -> list[tuple[str, str, Path]]:
    found = []
    for job in jobs:
        for result_path in sorted(job.glob("*/result.json")):
            result = json.loads(result_path.read_text("utf-8"))
            name = result["task_name"].split("/")[-1]
            # An agent can plant a file of the same name in /logs/artifacts.
            archive = result_path.parent / "artifacts" / SUBMISSION
            if name in names and archive.is_file():
                found.append((name, f"job:{job.name}", archive))
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--task-ids", nargs="+", metavar="HARBOR_ID")
    parser.add_argument("--modes", nargs="*", choices=MODES, default=[])
    parser.add_argument("--jobs", nargs="*", type=Path, default=[])
    parser.add_argument("--original-image", default="harnessbench/grader:local")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.modes and not args.jobs:
        parser.error("provide --modes or --jobs to select submissions")
    source = args.source_dir.resolve()

    manifest = json.loads((args.dataset / "manifest.json").read_text("utf-8"))["tasks"]
    names = [name for name in manifest if not args.task_ids or name in args.task_ids]
    relative = {}
    for name in names:
        record = manifest[name]
        suite = "" if record["suite"] == "general" else "suites/multimodal26/"
        path = (source / f"{suite}tasks" / record["source_task_id"]).resolve()
        relative[name] = path.relative_to(source).as_posix()

    with tempfile.TemporaryDirectory(prefix="hb-compare-") as temporary:
        work = [
            (name, mode, None)
            for name in names
            # Prepared tasks have no static submission; compare their real trials.
            if not (args.dataset / name / "environment/control/task").exists()
            and not (args.dataset / name / "environment/controller").exists()
            for mode in args.modes
            if mode != "npm-leftover" or manifest[name]["suite"] == "multimodal"
        ] + job_submissions([path.resolve() for path in args.jobs], set(names))

        with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
            needed = sorted({name for name, _, _ in work})
            images = dict(
                zip(
                    needed,
                    pool.map(lambda n: build_verifier(args.dataset / n), needed),
                    strict=True,
                )
            )

            def run(item: tuple[str, str, Path | None]) -> dict[str, Any]:
                name, mode, submission = item
                row: dict[str, Any]
                try:
                    if submission is None:
                        submission = Path(temporary).resolve() / f"{name}-{mode}.tar.gz"
                        synthesize(
                            source / relative[name],
                            "reference" if mode == "npm-leftover" else mode,
                            submission,
                        )
                    if mode == "npm-leftover":
                        control = args.dataset.resolve() / name / "environment/control"
                        captured = submission.with_suffix(".captured.gz")
                        capture_npm(
                            control,
                            source / "docker/harnesses/codex/entrypoint.sh",
                            submission,
                            captured,
                            images[name],
                        )
                    else:
                        captured = submission
                    original = grade_original(
                        source, relative[name], submission, args.original_image
                    )
                    harbor = grade_harbor(images[name], captured)
                    row = compare(original, harbor)
                except (RuntimeError, OSError, ValueError, KeyError) as exc:
                    row = {"match": False, "error": f"{type(exc).__name__}: {exc}"}
                print("MATCH" if row["match"] else "DIFF ", name, mode, flush=True)
                return {"task": name, "submission": mode, **row}

            rows = list(pool.map(run, work))
        for image in images.values():
            docker("image", "rm", image, check=False)

    matched = sum(row["match"] for row in rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            {"compared": len(rows), "matched": matched, "rows": rows},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"compared={len(rows)} matched={matched} report={args.output}")
    return 0 if rows and matched == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
