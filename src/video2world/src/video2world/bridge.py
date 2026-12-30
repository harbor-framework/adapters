"""Public profile checks and final grading in Harbor's separate verifier."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import io
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

MAX_PACKAGE_BYTES = 2 * 1024**3
ROBODOJO_REVISION = "25691aa78fb34bbbe798aa3d880d57ef2788f696"
DEFAULT_CHECK_URL = "http://evaluator:8080"
FALLBACK_CHECK_URL = "http://127.0.0.1:8080"


def _check_relative_path(
    root: Path, value: object, label: str, errors: list[str]
) -> Path | None:
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        errors.append(f"{label} must be a package-relative path without '..': {value!r}")
        return None
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root):
        errors.append(f"{label} escapes package root: {value!r}")
        return None
    return resolved


def _check_library_id(value: object, label: str, errors: list[str]) -> None:
    if (
        not isinstance(value, str)
        or not value
        or "/" in value
        or "\\" in value
        or value in (".", "..")
        or Path(value).is_absolute()
        or Path(value).parts != (value,)
    ):
        errors.append(
            f"{label} must be a single library model identifier without path separators: {value!r}"
        )


def _check_entities_paths(
    root: Path, scene: dict, label: str, errors: list[str]
) -> None:
    entities = []
    for key in ("objects", "props"):
        items = scene.get(key)
        if isinstance(items, list):
            entities.extend(items)
    if isinstance(scene.get("table"), dict):
        entities.append(scene["table"])
    for entity in entities:
        if not isinstance(entity, dict):
            continue
        name = entity.get("name", "<unnamed>")
        for field in ("mesh_path", "collision_path", "geometry_npz", "asset_path"):
            _check_relative_path(root, entity.get(field), f"{label}.{name}.{field}", errors)
        if "library_id" in entity and entity["library_id"] is not None:
            _check_library_id(entity["library_id"], f"{label}.{name}.library_id", errors)


def protocol_error(root: Path) -> str | None:
    """Return an error string if protocol.json exists but is not a valid JSON object."""
    protocol_path = root / "protocol.json"
    if not protocol_path.exists() and not protocol_path.is_symlink():
        return None
    if protocol_path.is_symlink() or not protocol_path.is_file():
        return "protocol.json must be a regular file"
    try:
        parsed = json.loads(protocol_path.read_text())
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return f"protocol.json is not valid JSON: {exc}"
    if not isinstance(parsed, dict):
        return "protocol.json must be a JSON object"
    return None


def package_path_errors(root: Path) -> list[str]:
    """Reject absolute or escaping package paths before invoking upstream checks/grading."""
    protocol_path = root / "protocol.json"
    if not protocol_path.is_file() or protocol_path.is_symlink():
        return []
    try:
        protocol = json.loads(protocol_path.read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(protocol, dict):
        return []
    resolved_root = root.resolve()
    errors: list[str] = []
    scene_candidates: list[Path] = []
    scene_file = _check_relative_path(
        resolved_root, protocol.get("scene_file"), "scene_file", errors
    )
    if scene_file is not None:
        scene_candidates.append(scene_file)
    scene = protocol.get("scene")
    if isinstance(scene, dict):
        scene_path = _check_relative_path(
            resolved_root, scene.get("path"), "scene.path", errors
        )
        if scene_path is not None:
            scene_candidates.append(scene_path)
        _check_entities_paths(resolved_root, scene, "scene", errors)
    actions = protocol.get("actions")
    if isinstance(actions, dict):
        _check_relative_path(
            resolved_root, actions.get("path"), "actions.path", errors
        )
        hands = actions.get("hands")
        if isinstance(hands, dict):
            for side in ("left", "right"):
                hand = hands.get(side)
                if isinstance(hand, dict):
                    for field in ("path", "finger_joints_path"):
                        _check_relative_path(
                            resolved_root,
                            hand.get(field),
                            f"actions.hands.{side}.{field}",
                            errors,
                        )
    task = protocol.get("task")
    if isinstance(task, dict):
        _check_relative_path(
            resolved_root, task.get("source_video"), "task.source_video", errors
        )
    for candidate in scene_candidates:
        if candidate.is_file() and not candidate.is_symlink():
            try:
                external_scene = json.loads(candidate.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(external_scene, dict):
                _check_entities_paths(
                    resolved_root, external_scene, str(candidate.relative_to(resolved_root)), errors
                )
    return errors


def package_files(root: Path) -> list[Path]:
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"submission artifact must be a directory: {root}")
    files = sorted(root.rglob("*"))
    size = 0
    for path in files:
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f"submission contains a symlink or special file: {path}")
        if path.is_file():
            size += path.stat().st_size
        if size > MAX_PACKAGE_BYTES:
            raise ValueError("submission exceeds the 2 GiB transport limit")
    return files


def pack(root: Path) -> bytes:
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        for path in package_files(root):
            archive.add(path, arcname=str(path.relative_to(root)), recursive=False)
    return stream.getvalue()


def unpack(payload: bytes, root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
        members = archive.getmembers()
        size = 0
        seen = set()
        for member in members:
            path = Path(member.name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or not path.parts
                or member.name in seen
            ):
                raise ValueError(f"invalid archive path: {member.name}")
            seen.add(member.name)
            if not (member.isfile() or member.isdir()):
                raise ValueError(f"archive link or special file: {member.name}")
            size += member.size
            if size > MAX_PACKAGE_BYTES:
                raise ValueError("archive exceeds the 2 GiB transport limit")
        # Only regular files/directories with relative paths passed the checks above.
        archive.extractall(root, members=members, filter="data")


def write_reward(report: dict, out: Path) -> None:
    if report.get("readiness") != "ready":
        raise RuntimeError(
            f"upstream score is blocked; inspect {out}/report/summary.json"
        )
    score = report.get("v2w_score")
    if (
        type(score) not in (int, float)
        or not math.isfinite(score)
        or not 0 <= score <= 100
    ):
        raise ValueError("ready upstream report has an invalid V2WScore")
    (out / "reward.txt").write_text(f"{score / 100:.17g}\n")


def request(url: str, package: Path) -> dict:
    payload = pack(package)
    if len(payload) > MAX_PACKAGE_BYTES:
        raise ValueError("compressed submission exceeds the 2 GiB transport limit")
    headers = {"Content-Type": "application/gzip"}
    urls = [url]
    if url == DEFAULT_CHECK_URL:
        urls.append(FALLBACK_CHECK_URL)
    last_error: urllib.error.URLError | None = None
    for target in urls:
        req = urllib.request.Request(target + "/check", data=payload, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5550) as response:
                return json.loads(response.read())
        except urllib.error.URLError as exc:
            if target == DEFAULT_CHECK_URL and isinstance(exc.reason, socket.gaierror):
                last_error = exc
                continue
            raise
    assert last_error is not None
    raise last_error


def grade(args) -> None:
    config = json.loads(args.config.read_text())
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    for name in ("reward.txt", "reward.json"):
        (out / name).unlink(missing_ok=True)
    preflight(args.root, args.data, config)
    row = config["configuration"]
    (out / "identity.json").write_text(
        json.dumps(
            {
                "family": row["family"],
                "sample": row["sample"],
                "upstream_revision": config["upstream_revision"],
                "manifest_sha256": config["manifest_sha256"],
            },
            indent=2,
        )
        + "\n"
    )
    # A completely absent artifact indicates a handoff/infrastructure failure.
    # Invalid agent contents (symlinks, >2 GiB, non-directory, escaping paths) score 0.
    if not args.package.exists() and not args.package.is_symlink():
        raise ValueError(f"submission artifact missing after handoff: {args.package}")
    package = out / "submission"
    try:
        package_files(args.package)
        path_errors = package_path_errors(args.package)
        if path_errors:
            raise ValueError("; ".join(path_errors))
    except ValueError as exc:
        (out / "package_error.txt").write_text(f"{exc}\n")
        package.mkdir(parents=True, exist_ok=True)
    else:
        proto_err = protocol_error(args.package)
        if proto_err:
            (out / "package_error.txt").write_text(f"{proto_err}\n")
        shutil.copytree(args.package, package)
    evaluate(row, package, out)
    report = json.loads((out / "report/summary.json").read_text())
    write_reward(report, out)


def evaluate(configuration: dict, package: Path, work: Path) -> None:
    from v2w import benchmark, paths, runner, scoring

    config = benchmark.Configuration(
        configuration["family"], configuration["sample"], configuration["metric_family"]
    )
    exp = runner.Experiment(work / "upstream/experiment")
    directory = exp.dir(config)
    directory.mkdir(parents=True)
    package.rename(directory / "pkg")
    protocol_path = directory / "pkg/protocol.json"
    proto_err = protocol_error(directory / "pkg")
    has_protocol = protocol_path.is_file()
    runner.dump(
        directory / "agent.json",
        {"package": has_protocol and not proto_err},
    )
    if not has_protocol and not proto_err:
        # Upstream's defined missing-submission failure, retained in the denominator.
        exp.evaluate(config, retry=False)
    elif proto_err:
        runner.dump(
            directory / "eval/eval.json",
            {
                "sample": config.sample,
                "build": False,
                "error": proto_err,
                "error_kind": "agent",
            },
        )
    else:
        tool, module, extra = benchmark.EVALUATORS[config.evaluator]
        ev = directory / "eval"
        ev.mkdir()
        cmd = [
            paths.tool(tool),
            "-m",
            module,
            "--run",
            str(directory / "pkg"),
            "--sample",
            str(config.sample_dir),
            "--out",
            str(ev / "eval.json"),
            *extra,
        ]
        (work / "command.json").write_text(json.dumps(cmd) + "\n")
        try:
            with (ev / "eval.log").open("w") as log:
                subprocess.run(
                    cmd,
                    cwd=paths.REPO,
                    env=paths.env(CUDA_VISIBLE_DEVICES=0),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=runner.EVAL_TIMEOUT,
                    check=True,
                )
            result = json.loads((ev / "eval.json").read_text())
            if not isinstance(result, dict):
                raise TypeError("upstream eval.json must contain an object")
            infra = runner.infra_error(ev)
            if infra and not result.get("build"):
                raise RuntimeError(f"upstream infrastructure error: {infra}")
        except (
            OSError,
            ValueError,
            TypeError,
            RuntimeError,
            subprocess.SubprocessError,
        ) as exc:
            if (ev / "eval.json").exists():
                (ev / "eval.json").rename(ev / "eval.command-output.json")
            runner.dump(
                ev / "eval.json",
                {
                    "sample": config.sample,
                    "build": None,
                    "error_kind": "evaluator",
                    "error": f"{type(exc).__name__}: {exc}; see eval.log",
                },
            )
    exp.metrics(config)
    record = json.loads((directory / "metrics.json").read_text())
    (work / "metrics.json").write_text(json.dumps(record, indent=2) + "\n")
    score_config = scoring.load_config()
    scope = scoring.make_scope([configuration], score_config)
    report = scoring.score(
        {(config.family, config.sample): record}, scope, score_config
    )
    scoring.write_report(report, work / "report")


def preflight(root: Path, data: Path, config: dict, *, check_only: bool = False) -> None:
    sys.path.insert(0, str(root))
    os.environ["V2W_DATA"] = str(data)
    manifest = data / "manifest.json"
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != config["manifest_sha256"]:
        raise ValueError("data manifest does not match the pinned release")
    rows = json.loads(manifest.read_text())["samples"]
    if config["configuration"] not in rows:
        raise ValueError("evaluator configuration differs from the pinned manifest")
    for relative, digest in config["source_files"].items():
        if hashlib.sha256((root / relative).read_bytes()).hexdigest() != digest:
            raise ValueError(f"upstream changed after task generation: {relative}")
    # Enforce upstream's exact wheel pins before accepting any package.
    for requirement in config["requirements"]:
        if "==" in requirement:
            name, expected = requirement.split("==")
            actual = importlib.metadata.version(name)
            if actual != expected:
                raise ValueError(f"runtime requires {requirement}, found {actual}")
    for tool in ("python", "twin_python", "isaac_python"):
        if tool in config["tools"]:
            interpreter = config["tools"][tool]
            if not Path(interpreter).is_file() or not os.access(interpreter, os.X_OK):
                raise ValueError(
                    f"{tool} is not executable in the runtime: {interpreter}"
                )
    if check_only:
        return
    metric_family = config["configuration"]["metric_family"]
    evaluator = metric_family.get("evaluator") or metric_family.get("eval2")
    if evaluator == "fb":
        # These upstream rig/library reads are unconditional, including for Push-T.
        importlib.import_module("v2w.tracks.furniture.sim")
        library = importlib.import_module("video2sim.bench.bridge_env")
        library.library_info()
        from v2w import paths

        sample = config["configuration"]["sample"]
        scene = json.loads(
            (data / "samples" / sample / "hidden/scene_gt.json").read_text()
        )
        for entity in scene["objects"] + scene["props"]:
            if entity.get("kind") == "mesh":
                recorded = Path(entity.get("mesh_path") or entity["collision_path"])
                if not recorded.is_file():
                    raise FileNotFoundError(
                        f"evaluator-only GT mesh required at {recorded}; release path: "
                        f"{paths.resolve(recorded)}; configure a read-only runtime mount "
                        "at the recorded path"
                    )
    if evaluator == "robodojo_native_task":
        source = config["tools"]["robodojo_source"]
        revision = subprocess.check_output(
            [
                "git",
                "-c",
                "safe.directory=*",
                "--git-dir",
                str(Path(source) / ".git"),
                "rev-parse",
                "HEAD",
            ],
            text=True,
        ).strip()
        if revision != ROBODOJO_REVISION:
            raise ValueError(f"RoboDojo must be checked out at {ROBODOJO_REVISION}")


def serve(args) -> None:
    config = json.loads(args.config.read_text())
    preflight(args.root, args.data, config, check_only=True)
    from v2w import benchmark
    from v2w.agents import checks

    row = config["configuration"]
    c = benchmark.Configuration(row["family"], row["sample"], row["metric_family"])

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/check":
                self.send_error(404)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= MAX_PACKAGE_BYTES:
                    raise ValueError("invalid request size (maximum 2 GiB)")
                with tempfile.TemporaryDirectory(
                    prefix="v2w-check-", dir=args.work
                ) as tmp:
                    pkg = Path(tmp) / "pkg"
                    unpack(self.rfile.read(size), pkg)
                    proto_err = protocol_error(pkg)
                    path_errors = [proto_err] if proto_err else package_path_errors(pkg)
                    result = {
                        "errors": path_errors
                        or checks.errors(c.profile, pkg, c.sample_dir)
                    }
                payload = json.dumps(result).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                RuntimeError,
                subprocess.SubprocessError,
                tarfile.TarError,
            ) as exc:
                self.send_error(500, f"{type(exc).__name__}: {exc}")

    args.work.mkdir(parents=True, exist_ok=True)
    HTTPServer(("0.0.0.0", args.port), Handler).serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    server = subs.add_parser("serve")
    server.add_argument("--root", type=Path, default=Path("/opt/video2world"))
    server.add_argument("--data", type=Path, default=Path("/data"))
    server.add_argument("--config", type=Path, default=Path("/adapter/config.json"))
    server.add_argument("--work", type=Path, default=Path("/work"))
    server.add_argument("--port", type=int, default=8080)
    check = subs.add_parser("check")
    check.add_argument("--task", type=Path, required=True)
    check.add_argument("package", type=Path, nargs="?")
    check.add_argument("--url", default="http://evaluator:8080")
    verifier = subs.add_parser("grade")
    verifier.add_argument("--package", type=Path, required=True)
    verifier.add_argument("--root", type=Path, default=Path("/opt/video2world"))
    verifier.add_argument("--data", type=Path, default=Path("/data"))
    verifier.add_argument("--config", type=Path, required=True)
    verifier.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "serve":
        serve(args)
    elif args.command == "grade":
        grade(args)
    else:
        spec = json.loads((args.task / "task.json").read_text())
        errors = request(args.url, args.package or Path(spec["out"]))["errors"]
        for error in errors:
            print("[FAIL] " + error)
        print("OK" if not errors else f"{len(errors)} error(s)")
        raise SystemExit(bool(errors))


if __name__ == "__main__":
    main()
