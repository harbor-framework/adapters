"""BrickBench verifier: upstream verify.py + flatten.py + bricknet-render + vqa.py.

Ports the exact evaluation logic from kulits/BrickAgent@b3df55e36c669b22ef089b13db1ee841907d09b3:
1. Untrusted build.py runs in an isolated Python 3.14 unprivileged subprocess (`builder`) with
   `/logs/verifier` locked to root and serializes the returned Assembly/Occurrence to JSON.
2. Clean physical verification (`brickagent.check`, part limits, inventory, connections) runs in a
   separate Python 3.14 process that never imports `build.py`. `mpd_geometry_reproduced` is logged
   as a metric rather than failing the build (matching upstream).
3. Submitted `/work/model.mpd` is flattened (`flatten.py`), rendered to 8 views at 1024x1024 / 64
   samples (`bricknet-render`), and judged by `google/gemma-4-31B-it` whenever it exists — even on
   invalid builds — so `valid` and ungated `vqa_gated`/`vqa_flat` are reported separately like
   upstream. `reward` is the adapter-defined single-trial composite (`vqa_gated` if valid else 0.0).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

# --- Upstream verify.py constants ---
LIMITS: dict[str, tuple[int, int | None]] = {
    "model": (1, 400),
    "val": (1, 100),
    "set": (400, 4000),
    "alt-build": (1, None),
}

# Upstream verify.py defines no fixed build timeout; default 300s covers 4,000-part Set builds.
DEFAULT_VERIFY_TIMEOUT_SEC = 300.0
DEFAULT_VERIFY_PYTHON = "/opt/verify-venv/bin/python"
EXIT_VERIFIER_ERROR = 2

# --- Upstream vqa.py / vlm.py constants ---
VIEWS = 8
DEFAULT_MODEL = "google/gemma-4-31B-it"
DEFAULT_REVISION = "842da3794eaa0b77d5f08bae87a17459d91ff475"

BINARY = """Say yes if the views support it and no if they do not. You must choose one of the two
for every question; there is no third option. Where the evidence is thin, decide on the balance
of what the eight views show."""

HEADER = """{intro}

It was built from this brief:
{prompt}

Answer the numbered questions below about THIS build. Use the views together -- a feature need
not be visible in every view. Judge only what you can see: do not assume a detail is present
because the brief asks for it, and do not infer hidden details from how such an object is
usually made. Keep one consistent assignment of objects to roles across all the questions.

{answer_policy}

{questions}

End your reply with exactly {count} lines, nothing after them, one per question:

<number>: <yes|no>
"""

LINE = re.compile(r"^\s*(\d+)\s*[:.)]\s*(yes|no)\b", re.IGNORECASE | re.MULTILINE)


class VerifierSetupError(RuntimeError):
    """Raised when verifier prerequisites fail before evaluating agent code."""


# --- Upstream verify.py helpers & clean two-process serialization ---


def geometry(data: bytes) -> dict[bytes, list[list[bytes]]]:
    """Each embedded file's part lines, sorted: same placements in another order are the same model."""
    files: dict[bytes, list[list[bytes]]] = {}
    name = b""
    for line in data.splitlines():
        if line.startswith(b"0 FILE "):
            name = line[7:].strip()
            files.setdefault(name, [])
        elif line.startswith(b"1 "):
            files.setdefault(name, []).append(line.split())
    return {name: sorted(lines) for name, lines in files.items()}


def rebuild(work: Path):
    """The Assembly returned by work/build.py's build(), imported with workspace first on sys.path."""
    sys.path.insert(0, str(work))
    spec = importlib.util.spec_from_file_location("build", work / "build.py")
    if spec is None or spec.loader is None:
        raise ValueError(f"Could not load spec from {work / 'build.py'}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build()


def _check_verifier_prerequisites(split: str):
    """Verify required imports, collision tolerance, and inventory before evaluating agent code."""
    try:
        import brickagent as b
        from bricknet import collision
    except Exception as exc:
        raise VerifierSetupError(f"Verifier dependency import failed: {type(exc).__name__}: {exc}") from exc

    if collision.TAU != 1.0:
        raise VerifierSetupError(f"Evaluation requires TAU=1.0 LDU, got {collision.TAU!r}")

    inventory = os.environ.get("BRICKAGENT_SET")
    if split == "alt-build" and not inventory:
        raise VerifierSetupError("Alt-Build is validated against its inventory; BRICKAGENT_SET is unset")
    try:
        inventory_bytes = Path(inventory).read_bytes() if inventory else None
    except OSError as exc:
        raise VerifierSetupError(f"Verifier inventory file unreadable ({inventory}): {exc}") from exc

    return b, collision, inventory, inventory_bytes


def serialize_shape(shape) -> dict:
    """Serialize a BrickAgent Assembly or Occurrence DAG to pure JSON data.

    Runs in the untrusted build worker so the clean check worker can reconstruct genuine
    Assembly/Occurrence/Pose/Connector objects without ever importing build.py.
    """
    from brickagent.model import Assembly, Occurrence

    if not isinstance(shape, (Assembly, Occurrence)):
        raise TypeError(f"build() must return an Assembly or Occurrence, got {type(shape).__name__}")

    assemblies: list[dict] = []
    asm_ids: dict[int, int] = {}
    visiting: set[int] = set()

    def encode_occurrence(occ: Occurrence) -> dict:
        what = occ.what
        if isinstance(what, Assembly):
            what_kind = "assembly"
            what_val: str | int = encode_assembly(what)
        elif isinstance(what, str):
            what_kind = "part"
            what_val = what
        else:
            raise TypeError(f"Unexpected occurrence target: {type(what).__name__}")
        return {
            "what_kind": what_kind,
            "what": what_val,
            "rot": [float(v) for v in occ.pose.rot],
            "t": [float(v) for v in occ.pose.t],
            "color": None if occ.color is None else int(occ.color),
        }

    def encode_connector(root_asm: Assembly, conn) -> dict:
        indices: list[int] = []
        children = root_asm._children
        for step in conn.path:
            idx = int(step.index)
            if not 0 <= idx < len(children) or children[idx]._key is not step._key:
                raise ValueError("Attachment connector is not bound into its owning assembly")
            indices.append(idx)
            children = step.what._children if isinstance(step.what, Assembly) else ()
        return {"path": indices, "native_index": int(conn.native_index)}

    def encode_assembly(asm: Assembly) -> int:
        obj_id = id(asm)
        if obj_id in asm_ids:
            return asm_ids[obj_id]
        if obj_id in visiting:
            raise ValueError("An Assembly cannot contain itself, directly or indirectly")
        visiting.add(obj_id)
        idx = len(assemblies)
        asm_ids[obj_id] = idx
        assemblies.append({})
        children_data = [encode_occurrence(child) for child in asm._children]
        attachments_data = [
            [encode_connector(asm, a), encode_connector(asm, c)]
            for a, c in asm._attachments
        ]
        assemblies[idx] = {
            "name": str(asm.name),
            "children": children_data,
            "attachments": attachments_data,
        }
        visiting.remove(obj_id)
        return idx

    if isinstance(shape, Assembly):
        root_idx = encode_assembly(shape)
        return {"kind": "assembly", "root": root_idx, "assemblies": assemblies}
    root_occ = encode_occurrence(shape)
    return {"kind": "occurrence", "root": root_occ, "assemblies": assemblies}


def deserialize_shape(data: dict):
    """Reconstruct genuine BrickAgent Assembly/Occurrence objects from serialized JSON data."""
    from brickagent.joints import Connector
    from brickagent.model import Assembly, Occurrence
    from brickagent.pose import Pose

    raw_assemblies = data["assemblies"]
    built: list[Assembly] = [Assembly(str(entry["name"])) for entry in raw_assemblies]

    for asm, entry in zip(built, raw_assemblies):
        for idx, child in enumerate(entry["children"]):
            pose = Pose(tuple(float(v) for v in child["rot"]), tuple(float(v) for v in child["t"]))
            if child["what_kind"] == "assembly":
                what = built[int(child["what"])]
                asm._subassemblies.add(what)
            elif child["what_kind"] == "part":
                what = str(child["what"])
            else:
                raise ValueError(f"Unknown occurrence target kind: {child['what_kind']!r}")
            color = None if child["color"] is None else int(child["color"])
            asm._children.append(Occurrence(asm.name, what, pose, color, idx))

    for asm, entry in zip(built, raw_assemblies):
        for raw_a, raw_b in entry["attachments"]:
            pair = []
            for raw_conn in (raw_a, raw_b):
                path_occs = []
                children = asm._children
                for step_idx in raw_conn["path"]:
                    occ = children[int(step_idx)]
                    path_occs.append(occ)
                    children = occ.what._children if isinstance(occ.what, Assembly) else ()
                pair.append(Connector(tuple(path_occs), int(raw_conn["native_index"])))
            asm._attachments.append((pair[0], pair[1]))

    if data["kind"] == "assembly":
        return built[int(data["root"])]
    if data["kind"] == "occurrence":
        root = data["root"]
        pose = Pose(tuple(float(v) for v in root["rot"]), tuple(float(v) for v in root["t"]))
        what = built[int(root["what"])] if root["what_kind"] == "assembly" else str(root["what"])
        color = None if root["color"] is None else int(root["color"])
        return Occurrence(None, what, pose, color, 0)
    raise ValueError(f"Unknown serialized shape kind: {data.get('kind')!r}")


def build_workspace(
    work: Path,
    split: str,
    assembly_out: Path,
    ready_file: Path | None = None,
) -> dict:
    """Phase 1 (untrusted `builder` worker): run build.py and serialize Assembly to JSON."""
    started = time.perf_counter()
    _, collision, inventory, inventory_bytes = _check_verifier_prerequisites(split)

    if ready_file is not None:
        ready_file.parent.mkdir(parents=True, exist_ok=True)
        ready_file.write_text("ready\n", encoding="utf-8")

    errors: list[str] = []
    report: dict = {"split": split, "collision": {"tau_ldu": collision.TAU}}
    try:
        report["build_sha256"] = hashlib.sha256((work / "build.py").read_bytes()).hexdigest()
        os.chdir(work)
        with redirect_stdout(sys.stderr):
            model = rebuild(work)
        if os.environ.get("BRICKAGENT_SET") != inventory:
            raise ValueError("The build changed the inventory setting")
        if inventory and Path(inventory).read_bytes() != inventory_bytes:
            raise ValueError("The build changed the inventory file")
        serialized = serialize_shape(model)
        assembly_out.parent.mkdir(parents=True, exist_ok=True)
        assembly_out.write_text(json.dumps(serialized), encoding="utf-8")
    except BaseException as exc:  # noqa: BLE001 — catch SystemExit/KeyboardInterrupt from build.py too
        errors.append(f"{type(exc).__name__}: {exc}")

    return dict(
        report,
        ok=not errors,
        status="completed",
        error_kind="agent" if errors else None,
        valid=not errors,
        errors=errors,
        seconds=time.perf_counter() - started,
    )


def check_assembly(
    assembly_path: Path,
    model_mpd_path: Path,
    split: str,
    *,
    build_sha256: str | None = None,
    build_seconds: float = 0.0,
) -> dict:
    """Phase 2 (clean worker, never imports build.py): run genuine brickagent.check() & stats."""
    started = time.perf_counter()
    b, collision, _, _ = _check_verifier_prerequisites(split)

    errors: list[str] = []
    report: dict = {"split": split, "collision": {"tau_ldu": collision.TAU}}
    if build_sha256 is not None:
        report["build_sha256"] = build_sha256

    try:
        raw = json.loads(assembly_path.read_text(encoding="utf-8"))
        model = deserialize_shape(raw)
        flat_parts = b.parts(model)
        report.update(
            parts=len(flat_parts),
            distinct_parts=len({p.stem for p in flat_parts}),
            authored_attachments=len(tuple(b.attachments(model))),
            part_color_counts=[
                [stem, color, count]
                for (stem, color), count in sorted(Counter((p.stem, p.color) for p in flat_parts).items())
            ],
        )
        minimum, maximum = LIMITS[split]
        if len(flat_parts) < minimum or (maximum is not None and len(flat_parts) > maximum):
            errors.append(f"{len(flat_parts)} parts outside {split} limits")
        expected = model_mpd_path.read_bytes()
        with tempfile.TemporaryDirectory() as folder:
            actual_path = b.write(model, Path(folder) / "model.mpd")
            actual = actual_path.read_bytes()
        # Match upstream scripts/verify.py: record geometry reproduction without failing the build.
        report.update(
            mpd_sha256=hashlib.sha256(expected).hexdigest(),
            mpd_geometry_reproduced=geometry(actual) == geometry(expected),
            mpd_reproduced_byte_for_byte=actual == expected,
        )
        try:
            with redirect_stdout(sys.stderr):
                b.check(model)
            report["full_default_check"] = "passed"
        except Exception as exc:  # noqa: BLE001 — match upstream verify.py catch-all
            report["full_default_check"] = "failed"
            errors.append(f"{type(exc).__name__}: {exc}")
        graph = b.connections(model)
        report.update(
            connected_components=len(graph.components),
            component_sizes=sorted(map(len, graph.components), reverse=True),
            native_connection_edges=len(graph.edges),
        )
    except Exception as exc:  # noqa: BLE001 — match upstream verify.py catch-all
        errors.append(f"{type(exc).__name__}: {exc}")

    return dict(
        report,
        status="completed",
        error_kind="agent" if errors else None,
        valid=not errors,
        errors=errors,
        seconds=build_seconds + (time.perf_counter() - started),
    )


def verify_workspace(
    work: Path,
    split: str,
    ready_file: Path | None = None,
) -> dict:
    """In-process helper combining setup check + build + verify (used by unit tests)."""
    started = time.perf_counter()
    b, collision, inventory, inventory_bytes = _check_verifier_prerequisites(split)

    if ready_file is not None:
        ready_file.parent.mkdir(parents=True, exist_ok=True)
        ready_file.write_text("ready\n", encoding="utf-8")

    errors: list[str] = []
    report: dict = {"split": split, "collision": {"tau_ldu": collision.TAU}}
    try:
        report["build_sha256"] = hashlib.sha256((work / "build.py").read_bytes()).hexdigest()
        os.chdir(work)
        with redirect_stdout(sys.stderr):
            model = rebuild(work)
        if os.environ.get("BRICKAGENT_SET") != inventory:
            raise ValueError("The build changed the inventory setting")
        if inventory and Path(inventory).read_bytes() != inventory_bytes:
            raise ValueError("The build changed the inventory file")
        flat_parts = b.parts(model)
        report.update(
            parts=len(flat_parts),
            distinct_parts=len({p.stem for p in flat_parts}),
            authored_attachments=len(tuple(b.attachments(model))),
            part_color_counts=[
                [stem, color, count]
                for (stem, color), count in sorted(Counter((p.stem, p.color) for p in flat_parts).items())
            ],
        )
        minimum, maximum = LIMITS[split]
        if len(flat_parts) < minimum or (maximum is not None and len(flat_parts) > maximum):
            errors.append(f"{len(flat_parts)} parts outside {split} limits")
        expected = (work / "model.mpd").read_bytes()
        with tempfile.TemporaryDirectory() as folder:
            actual_path = b.write(model, Path(folder) / "model.mpd")
            actual = actual_path.read_bytes()
        report.update(
            mpd_sha256=hashlib.sha256(expected).hexdigest(),
            mpd_geometry_reproduced=geometry(actual) == geometry(expected),
            mpd_reproduced_byte_for_byte=actual == expected,
        )
        try:
            with redirect_stdout(sys.stderr):
                b.check(model)
            report["full_default_check"] = "passed"
        except Exception as exc:  # noqa: BLE001 — match upstream verify.py catch-all
            report["full_default_check"] = "failed"
            errors.append(f"{type(exc).__name__}: {exc}")
        graph = b.connections(model)
        report.update(
            connected_components=len(graph.components),
            component_sizes=sorted(map(len, graph.components), reverse=True),
            native_connection_edges=len(graph.edges),
        )
    except BaseException as exc:  # noqa: BLE001 — catch SystemExit from build.py too
        errors.append(f"{type(exc).__name__}: {exc}")
    return dict(
        report,
        status="completed",
        error_kind="agent" if errors else None,
        valid=not errors,
        errors=errors,
        seconds=time.perf_counter() - started,
    )


# --- Upstream flatten.py logic ---


def _mpd_files(text: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    name, lead = None, []
    for line in text.splitlines():
        if line.startswith("0 FILE "):
            name = line[7:].strip().lower()
            found.setdefault(name, [])
            found.setdefault("", found[name])
        elif line.strip() != "0 NOFILE":
            (found.setdefault(name, []) if name else lead).append(line)
    return found or {"": lead}


def _mpd_parts(found: dict, name: str = "", pose=None, color: str = "16", above: tuple = ()) -> list:
    if pose is None:
        pose = np.eye(4)
    rows = [line.split() for line in found[name]]
    return [
        placed
        for fields in rows
        if len(fields) >= 15 and fields[0] == "1"
        for placed in _mpd_expand(found, fields, name, pose, color, above)
    ]


def _mpd_expand(found: dict, fields: list[str], name: str, pose, color: str, above: tuple) -> list:
    values = np.array(fields[2:14], dtype=float)
    local = np.eye(4)
    local[:3, 3], local[:3, :3] = values[:3], values[3:].reshape(3, 3)
    child, shade = " ".join(fields[14:]), color if fields[1] == "16" else fields[1]
    if child.lower() in found and child.lower() not in above:
        return _mpd_parts(found, child.lower(), pose @ local, shade, (*above, name))
    return [(shade, pose @ local, child)]


def _fmt_number(value: float) -> str:
    return f"{round(value, 6) + 0.0:.6f}".rstrip("0").rstrip(".")


def flatten_mpd(text: str, title: str) -> str:
    """Exact upstream flatten.flat(): expand embedded files into flat LDraw text."""
    rows = [
        " ".join(["1", shade, *map(_fmt_number, [*pose[:3, 3], *pose[:3, :3].ravel()]), part])
        for shade, pose, part in _mpd_parts(_mpd_files(text))
    ]
    return "\n".join([f"0 {title}", f"0 Name: {title}.ldr", *rows]) + "\n"


# --- Upstream vqa.py logic ---


def format_vqa_prompt(task: dict) -> str:
    """Exact upstream vqa.text() question sheet for one task."""
    return HEADER.format(
        intro=f"You are shown {VIEWS} views of a single LEGO build, photographed from {VIEWS} angles around it.",
        prompt=task["prompt"],
        answer_policy=BINARY,
        questions="\n".join(f"{i}. {q['question']}" for i, q in enumerate(task["questions"], 1)),
        count=len(task["questions"]),
    )


def parse_vqa_reply(task: dict, content: str) -> dict[str, str] | None:
    """Exact upstream vqa.answers() parser."""
    got = {int(m.group(1)): m.group(2).lower() for m in LINE.finditer(content)}
    numbered = list(enumerate((q["key"] for q in task["questions"]), 1))
    if all(n in got for n, _ in numbered):
        return {key: got[n] for n, key in numbered}
    return None


def score_vqa(task: dict, verdicts: dict[str, str]) -> dict[str, float]:
    """Exact upstream vqa.scores(): flat and dependency-gated fraction yes."""
    graph = {q["key"]: q.get("dependencies", []) for q in task["questions"]}

    def passed(key: str, seen: tuple = ()) -> bool:
        return (
            key not in seen
            and verdicts.get(key) == "yes"
            and all(passed(dep, (*seen, key)) for dep in graph.get(key, []))
        )

    return {
        "flat": sum(v == "yes" for v in verdicts.values()) / len(verdicts),
        "gated": sum(map(passed, graph)) / len(graph),
    }


def _resolve_local_model_dir(model_id: str, revision: str, cache_dir: Path | None) -> Path | None:
    """Locate a pre-populated local HF snapshot so read-only cache mounts need zero writes."""
    if cache_dir is None or not cache_dir.is_dir():
        return None
    repo_folder = "models--" + model_id.replace("/", "--")
    candidates = (
        cache_dir / "hub" / repo_folder / "snapshots" / revision,
        cache_dir / repo_folder / "snapshots" / revision,
        cache_dir / revision,
        cache_dir,
    )
    for cand in candidates:
        if (cand / "config.json").is_file():
            return cand
    return None


def run_vqa_judge(task: dict, view_paths: list[Path], model_id: str, revision: str) -> tuple[str, str]:
    """Run upstream vlm.Judge (Gemma 4 31B greedy, enable_thinking=False) on 8 views."""
    import torch
    from PIL import Image
    from transformers import AutoModelForMultimodalLM, AutoProcessor

    cache_env = os.environ.get("BRICKBENCH_HF_CACHE_DIR", "").strip() or None
    hf_token = os.environ.get("HF_TOKEN", "").strip() or None
    local_dir = _resolve_local_model_dir(model_id, revision, Path(cache_env) if cache_env else None)

    if local_dir is not None:
        source_label = f"local:{local_dir}"
        processor = AutoProcessor.from_pretrained(str(local_dir), padding_side="left", local_files_only=True)
        model = AutoModelForMultimodalLM.from_pretrained(
            str(local_dir), dtype="auto", device_map="auto", local_files_only=True
        )
    else:
        source_label = f"hub:{model_id}@{revision}"
        hub_kwargs = {"revision": revision, "cache_dir": cache_env, "token": hf_token}
        processor = AutoProcessor.from_pretrained(model_id, padding_side="left", **hub_kwargs)
        model = AutoModelForMultimodalLM.from_pretrained(model_id, dtype="auto", device_map="auto", **hub_kwargs)

    images = [Image.open(p).convert("RGB") for p in view_paths[:VIEWS]]
    prompt_text = format_vqa_prompt(task)
    conversations = [
        [
            {
                "role": "user",
                "content": [{"type": "image", "image": img} for img in images]
                + [{"type": "text", "text": prompt_text}],
            }
        ]
    ]
    inputs = processor.apply_chat_template(
        conversations,
        tokenize=True,
        return_dict=True,
        return_tensors="pt",
        add_generation_prompt=True,
        enable_thinking=False,
        processor_kwargs={"padding": True},
    ).to(model.device)
    with torch.inference_mode():
        outputs = model.generate(**inputs, max_new_tokens=2048, do_sample=False)
    decoded = processor.batch_decode(outputs[:, inputs["input_ids"].shape[-1] :], skip_special_tokens=True)
    return decoded[0], source_label


def _clear_reward_files(log_dir: Path) -> None:
    """Remove any reward files so Harbor never reads a stale or forged reward on error paths."""
    for name in ("reward.json", "reward.txt"):
        path = log_dir / name
        if path.is_symlink() or path.exists():
            try:
                path.unlink()
            except OSError:
                pass


def _write_reward(
    log_dir: Path,
    *,
    reward: float,
    valid: float,
    vqa_gated: float,
    vqa_flat: float,
    mpd_geometry_reproduced: float,
) -> None:
    payload = {
        "reward": float(reward),
        "valid": float(valid),
        "vqa_gated": float(vqa_gated),
        "vqa_flat": float(vqa_flat),
        "mpd_geometry_reproduced": float(mpd_geometry_reproduced),
    }
    (log_dir / "reward.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _stage_workspace(work_dir: Path, sandbox_work: Path) -> tuple[list[str], list[str]]:
    """Copy /work into staging without dereferencing symlinks as root.

    Escaping or dangling symlinks (e.g., `/work/.venv/bin/python` or `/work/brickagent`) are
    skipped with a warning rather than failing the build; any build that relies on them fails on
    its own without ever leaking root-only files.
    """
    sandbox_work.mkdir(parents=True, exist_ok=True)
    if not work_dir.exists():
        return [], []
    if work_dir.is_symlink() or not work_dir.is_dir():
        return ["Workspace path is not a regular directory"], []

    root_resolved = work_dir.resolve()
    errors: list[str] = []
    warnings: list[str] = []

    def copy_dir(src_dir: Path, dst_dir: Path) -> None:
        for entry in sorted(src_dir.iterdir()):
            rel = entry.relative_to(work_dir).as_posix()
            dst_entry = dst_dir / entry.name
            if entry.is_symlink():
                raw_target = os.readlink(entry)
                target_path = Path(raw_target)
                resolved = (
                    target_path.resolve(strict=False)
                    if target_path.is_absolute()
                    else (entry.parent / target_path).resolve(strict=False)
                )
                if not resolved.is_relative_to(root_resolved):
                    warnings.append(f"Skipped symlink escaping workspace: {rel} -> {raw_target}")
                    continue
                if not resolved.exists():
                    warnings.append(f"Skipped dangling symlink in workspace: {rel} -> {raw_target}")
                    continue
                os.symlink(raw_target, dst_entry)
            elif entry.is_dir():
                dst_entry.mkdir(parents=True, exist_ok=True)
                copy_dir(entry, dst_entry)
            elif entry.is_file():
                shutil.copyfile(entry, dst_entry, follow_symlinks=False)
            else:
                warnings.append(f"Skipped non-regular file in workspace: {rel}")

    copy_dir(work_dir, sandbox_work)
    return errors, warnings


def _chown_tree_nofollow(root_dir: Path, uid: int, gid: int) -> None:
    """Recursively chown a staging tree without following symlinks."""
    os.chown(root_dir, uid, gid, follow_symlinks=False)
    for entry in root_dir.iterdir():
        if entry.is_symlink():
            os.chown(entry, uid, gid, follow_symlinks=False)
        elif entry.is_dir():
            _chown_tree_nofollow(entry, uid, gid)
        else:
            os.chown(entry, uid, gid, follow_symlinks=False)


def _kill_builder_processes(uid: int) -> None:
    """Terminate any leftover processes owned by `builder` after the untrusted build worker exits."""
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return
    my_pid = os.getpid()
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == my_pid:
            continue
        try:
            if entry.stat().st_uid == uid:
                os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def _run_process_group(cmd: list[str], *, env: dict[str, str], timeout: float, user: str | None = None):
    """Run a subprocess in its own process group and kill the entire group on completion/timeout."""
    kwargs: dict = {
        "env": env,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "start_new_session": True,
    }
    if user is not None:
        kwargs["user"] = user

    proc = subprocess.Popen(cmd, **kwargs)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.communicate()
        raise
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass


def _resolve_verify_python() -> str:
    """Select the Python 3.14 verify runtime matching the agent container."""
    configured = os.environ.get("BRICKBENCH_VERIFY_PYTHON", "").strip()
    if configured:
        return configured
    if Path(DEFAULT_VERIFY_PYTHON).is_file():
        return DEFAULT_VERIFY_PYTHON
    return sys.executable


def _verify_timeout_sec() -> float:
    raw = os.environ.get("BRICKBENCH_VERIFY_TIMEOUT_SEC", "").strip()
    if not raw:
        return DEFAULT_VERIFY_TIMEOUT_SEC
    value = float(raw)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"BRICKBENCH_VERIFY_TIMEOUT_SEC must be a finite positive number, got {raw!r}")
    return value


def _verifier_error_report(split: str, message: str) -> dict:
    return {
        "split": split,
        "status": "verifier_error",
        "error_kind": "verifier",
        "valid": False,
        "errors": [message],
    }


def _worker_env(use_builder: bool, split: str, inventory_path: Path | None) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": "/home/builder" if use_builder else os.environ.get("HOME", "/tmp"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "BRICKNET_DATA": os.environ.get("BRICKNET_DATA", "/opt/bricknet"),
        "BRICKNET_CATALOG": os.environ.get("BRICKNET_CATALOG", "v1"),
        "BRICKAGENT_LDRAW": os.environ.get("BRICKAGENT_LDRAW", "/opt/ldraw"),
        "EGL_PLATFORM": "surfaceless",
        "LIBGL_ALWAYS_SOFTWARE": "1",
    }
    if split == "alt-build" and inventory_path is not None:
        env["BRICKAGENT_SET"] = str(inventory_path)
    return env


def _run_verify_subprocesses(
    work_dir: Path,
    split: str,
    inventory_path: Path | None,
    staging_dir: Path,
    *,
    tests_dir: Path = Path("/tests"),
) -> tuple[dict, Path]:
    """Run build.py in unprivileged Process 1 (`builder`), then check() in clean Process 2."""
    sandbox_work = staging_dir / "work"
    build_dir = staging_dir / "build-out"
    check_dir = staging_dir / "check-out"
    build_dir.mkdir(parents=True, exist_ok=True)
    check_dir.mkdir(parents=True, exist_ok=True)
    build_report_json = build_dir / "build_report.json"
    assembly_json = build_dir / "assembly.json"
    ready_file = build_dir / "ready"
    check_report_json = check_dir / "verification.json"

    stage_errors, stage_warnings = _stage_workspace(work_dir, sandbox_work)
    if stage_errors:
        return (
            {
                "split": split,
                "status": "completed",
                "error_kind": "agent",
                "valid": False,
                "errors": stage_errors,
                "staging_warnings": stage_warnings,
            },
            sandbox_work,
        )

    # Snapshot submitted model.mpd outside the builder-writable staging directory so build.py cannot
    # tamper with it during Process 1.
    staged_mpd = check_dir / "submitted_model.mpd"
    src_mpd = sandbox_work / "model.mpd"
    if src_mpd.exists() and src_mpd.resolve().is_relative_to(sandbox_work.resolve()) and src_mpd.is_file():
        shutil.copyfile(src_mpd, staged_mpd)

    use_builder = os.geteuid() == 0
    builder_uid: int | None = None
    if use_builder:
        import pwd

        # Defense-in-depth: keep hidden VQA questions unreadable to `builder`.
        task_json = tests_dir / "task.json"
        if task_json.is_file():
            os.chmod(task_json, 0o600)
        pw = pwd.getpwnam("builder")
        builder_uid = pw.pw_uid
        os.chmod(staging_dir, 0o755)
        os.chmod(check_dir, 0o700)
        _chown_tree_nofollow(sandbox_work, pw.pw_uid, pw.pw_gid)
        _chown_tree_nofollow(build_dir, pw.pw_uid, pw.pw_gid)

    verify_python = _resolve_verify_python()
    if not Path(verify_python).is_file():
        return _verifier_error_report(split, f"Verify Python interpreter not found: {verify_python}"), sandbox_work

    try:
        timeout_sec = _verify_timeout_sec()
    except ValueError as exc:
        return _verifier_error_report(split, str(exc)), sandbox_work

    # Process 1: Untrusted `build.py` execution as unprivileged `builder`.
    build_env = _worker_env(use_builder, split, inventory_path)
    build_cmd = [
        verify_python,
        str(Path(__file__).resolve()),
        "--build-only",
        str(sandbox_work),
        "--split",
        split,
        "--output",
        str(build_report_json),
        "--assembly-out",
        str(assembly_json),
        "--ready-file",
        str(ready_file),
    ]

    try:
        proc1 = _run_process_group(
            build_cmd,
            env=build_env,
            timeout=timeout_sec,
            user="builder" if use_builder else None,
        )
    except subprocess.TimeoutExpired:
        if builder_uid is not None:
            _kill_builder_processes(builder_uid)
        if ready_file.is_file():
            return (
                {
                    "split": split,
                    "status": "agent_timeout",
                    "error_kind": "agent",
                    "valid": False,
                    "errors": [f"TimeoutExpired: agent build() exceeded {timeout_sec:g}s"],
                    "staging_warnings": stage_warnings,
                },
                sandbox_work,
            )
        return (
            _verifier_error_report(
                split,
                f"TimeoutExpired: verifier worker failed to initialize within {timeout_sec:g}s",
            ),
            sandbox_work,
        )
    except OSError as exc:
        if builder_uid is not None:
            _kill_builder_processes(builder_uid)
        return _verifier_error_report(split, f"Failed to start build subprocess: {exc}"), sandbox_work
    finally:
        if builder_uid is not None:
            _kill_builder_processes(builder_uid)

    if not build_report_json.is_file():
        err_tail = (proc1.stderr or proc1.stdout or "").strip()[-500:]
        if ready_file.is_file() and proc1.returncode != EXIT_VERIFIER_ERROR:
            return (
                {
                    "split": split,
                    "status": "completed",
                    "error_kind": "agent",
                    "valid": False,
                    "errors": [
                        f"build.py exited prematurely (rc={proc1.returncode}) without returning an assembly: {err_tail}"
                    ],
                    "staging_warnings": stage_warnings,
                },
                sandbox_work,
            )
        return (
            _verifier_error_report(
                split,
                f"build subprocess exited {proc1.returncode} without writing report: {err_tail}",
            ),
            sandbox_work,
        )

    try:
        build_report = json.loads(build_report_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _verifier_error_report(split, f"Malformed build report: {exc}"), sandbox_work

    if proc1.returncode == EXIT_VERIFIER_ERROR or build_report.get("status") == "verifier_error":
        build_report["status"] = "verifier_error"
        build_report["error_kind"] = "verifier"
        build_report["valid"] = False
        return build_report, sandbox_work

    if not build_report.get("ok"):
        build_report["staging_warnings"] = stage_warnings
        return build_report, sandbox_work

    if not assembly_json.is_file():
        return _verifier_error_report(split, "build succeeded but assembly.json was not written"), sandbox_work

    if not staged_mpd.is_file():
        return (
            {
                "split": split,
                "build_sha256": build_report.get("build_sha256"),
                "status": "completed",
                "error_kind": "agent",
                "valid": False,
                "errors": ["FileNotFoundError: model.mpd not found in workspace"],
                "seconds": build_report.get("seconds", 0.0),
                "staging_warnings": stage_warnings,
            },
            sandbox_work,
        )

    # Process 2: Clean verification process that NEVER imports build.py or adds /work to sys.path.
    check_env = _worker_env(False, split, inventory_path)
    check_cmd = [
        verify_python,
        str(Path(__file__).resolve()),
        "--check-only",
        str(assembly_json),
        "--model-mpd",
        str(staged_mpd),
        "--split",
        split,
        "--output",
        str(check_report_json),
        "--build-sha256",
        str(build_report.get("build_sha256", "")),
        "--build-seconds",
        str(build_report.get("seconds", 0.0)),
    ]
    try:
        proc2 = _run_process_group(check_cmd, env=check_env, timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        return (
            {
                "split": split,
                "status": "agent_timeout",
                "error_kind": "agent",
                "valid": False,
                "errors": [f"TimeoutExpired: physical check exceeded {timeout_sec:g}s"],
                "staging_warnings": stage_warnings,
            },
            sandbox_work,
        )
    except OSError as exc:
        return _verifier_error_report(split, f"Failed to start check subprocess: {exc}"), sandbox_work

    if not check_report_json.is_file():
        err_tail = (proc2.stderr or proc2.stdout or "").strip()[-500:]
        return (
            _verifier_error_report(
                split,
                f"check subprocess exited {proc2.returncode} without writing report: {err_tail}",
            ),
            sandbox_work,
        )

    try:
        report = json.loads(check_report_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _verifier_error_report(split, f"Malformed check report: {exc}"), sandbox_work

    if proc2.returncode == EXIT_VERIFIER_ERROR or report.get("status") == "verifier_error":
        report["status"] = "verifier_error"
        report["error_kind"] = "verifier"
        report["valid"] = False
        return report, sandbox_work

    if stage_warnings:
        report["staging_warnings"] = stage_warnings
    return report, sandbox_work


def _render_and_judge_mpd(
    task: dict,
    mpd_path: Path,
    staging: Path,
    log_dir: Path,
) -> tuple[bool, float, float]:
    """Flatten, render, and VQA-judge submitted model.mpd (upstream evaluates VQA regardless of Valid).

    Returns (ok, vqa_gated, vqa_flat). ok=False indicates a verifier/judge failure (no reward written).
    """
    split = task["split"]
    if not mpd_path.is_file() or mpd_path.is_symlink():
        return True, 0.0, 0.0

    try:
        ldr_text = flatten_mpd(mpd_path.read_text(encoding="utf-8", errors="replace"), task["id"])
    except Exception as exc:  # noqa: BLE001 — malformed agent MPD is unrenderable, not verifier crash
        vqa_record = {
            "ok": False,
            "reason": f"flatten_error: {type(exc).__name__}: {exc}",
            "task": task["id"],
            "split": split,
            "gated": 0.0,
            "flat": 0.0,
        }
        (log_dir / "vqa.json").write_text(json.dumps(vqa_record, indent=2) + "\n", encoding="utf-8")
        return True, 0.0, 0.0

    if not any(line.startswith("1 ") for line in ldr_text.splitlines()):
        vqa_record = {
            "ok": False,
            "reason": "empty_mpd: no placed parts to render",
            "task": task["id"],
            "split": split,
            "gated": 0.0,
            "flat": 0.0,
        }
        (log_dir / "vqa.json").write_text(json.dumps(vqa_record, indent=2) + "\n", encoding="utf-8")
        return True, 0.0, 0.0

    ldr_path = staging / f"{task['id']}.ldr"
    ldr_path.write_text(ldr_text, encoding="utf-8")

    renders_dir = log_dir / "renders"
    renders_dir.mkdir(parents=True, exist_ok=True)
    render_device = os.environ.get("BRICKBENCH_RENDER_DEVICE", "GPU").strip() or "GPU"
    render_cmd = [
        "bricknet-render",
        str(ldr_path),
        str(renders_dir),
        "--views",
        str(VIEWS),
        "--resolution",
        "1024x1024",
        "--samples",
        "64",
        "--device",
        render_device,
    ]
    print(f"[brickbench] rendering {task['id']}: {' '.join(render_cmd)}", flush=True)
    subprocess.run(render_cmd, check=True)

    view_paths = sorted(renders_dir.glob("*.png"))
    if len(view_paths) < VIEWS:
        raise RuntimeError(f"bricknet-render produced {len(view_paths)} PNGs, expected {VIEWS}")

    model_id = os.environ.get("BRICKBENCH_VLM_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    revision = os.environ.get("BRICKBENCH_VLM_REVISION", DEFAULT_REVISION).strip() or DEFAULT_REVISION
    print(f"[brickbench] running VQA judge ({model_id}@{revision}) on {len(view_paths)} views", flush=True)
    reply, model_source = run_vqa_judge(task, view_paths, model_id, revision)
    verdicts = parse_vqa_reply(task, reply)

    if verdicts is None:
        vqa_record = {
            "ok": False,
            "task": task["id"],
            "split": split,
            "model": model_id,
            "revision": revision,
            "model_source": model_source,
            "reply": reply,
        }
        (log_dir / "vqa.json").write_text(json.dumps(vqa_record, indent=2) + "\n", encoding="utf-8")
        print(f"[brickbench] VQA judge reply could not be parsed for {task['id']}", file=sys.stderr)
        return False, 0.0, 0.0

    vqa_scores = score_vqa(task, verdicts)
    vqa_record = {
        "ok": True,
        "task": task["id"],
        "split": split,
        "model": model_id,
        "revision": revision,
        "model_source": model_source,
        "verdicts": verdicts,
        "gated": vqa_scores["gated"],
        "flat": vqa_scores["flat"],
        "reply": reply,
    }
    (log_dir / "vqa.json").write_text(json.dumps(vqa_record, indent=2) + "\n", encoding="utf-8")
    return True, vqa_scores["gated"], vqa_scores["flat"]


def grade(
    *,
    tests_dir: Path = Path("/tests"),
    work_dir: Path = Path("/work"),
    log_dir: Path = Path("/logs/verifier"),
) -> int:
    log_dir.mkdir(parents=True, exist_ok=True)
    _clear_reward_files(log_dir)
    is_root = os.geteuid() == 0
    if is_root:
        # Lock /logs/verifier to root before spawning untrusted build.py so builder cannot forge reward.json.
        os.chown(log_dir, 0, 0)
        os.chmod(log_dir, 0o700)

    task = json.loads((tests_dir / "task.json").read_text(encoding="utf-8"))
    split = task["split"]
    inventory_path = tests_dir / "inventory.json" if split == "alt-build" else None

    try:
        with tempfile.TemporaryDirectory(prefix="brickbench-grade-") as tmp:
            staging = Path(tmp)
            report, sandbox_work = _run_verify_subprocesses(
                work_dir,
                split,
                inventory_path,
                staging,
                tests_dir=tests_dir,
            )
            (log_dir / "verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

            if report.get("status") == "verifier_error" or report.get("error_kind") == "verifier":
                _clear_reward_files(log_dir)
                print(
                    f"[brickbench] verifier error ({task['id']}): {report.get('errors')}",
                    file=sys.stderr,
                    flush=True,
                )
                return 1

            # Upstream paper §4.4: render and VQA-judge submitted /work/model.mpd whenever it exists,
            # regardless of whether physical validation passed.
            submitted_mpd = staging / "check-out" / "submitted_model.mpd"
            if not submitted_mpd.is_file():
                fallback_mpd = sandbox_work / "model.mpd"
                if fallback_mpd.is_file() and not fallback_mpd.is_symlink():
                    submitted_mpd = fallback_mpd

            vqa_ok, vqa_gated, vqa_flat = _render_and_judge_mpd(task, submitted_mpd, staging, log_dir)
            if not vqa_ok:
                _clear_reward_files(log_dir)
                return 1

            is_valid = bool(report.get("valid"))
            valid_score = 1.0 if is_valid else 0.0
            reward_score = vqa_gated if is_valid else 0.0
            repro_score = 1.0 if report.get("mpd_geometry_reproduced") else 0.0
            _write_reward(
                log_dir,
                reward=reward_score,
                valid=valid_score,
                vqa_gated=vqa_gated,
                vqa_flat=vqa_flat,
                mpd_geometry_reproduced=repro_score,
            )
            print(
                f"[brickbench] {task['id']}: valid={valid_score:.1f} vqa_gated={vqa_gated:.4f} "
                f"vqa_flat={vqa_flat:.4f} reward={reward_score:.4f}",
                flush=True,
            )
            return 0
    except BaseException:
        _clear_reward_files(log_dir)
        raise
    finally:
        if is_root:
            try:
                os.chmod(log_dir, 0o755)
            except OSError:
                pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", type=Path, default=None)
    parser.add_argument("--build-only", type=Path, default=None)
    parser.add_argument("--check-only", type=Path, default=None)
    parser.add_argument("--model-mpd", type=Path, default=None)
    parser.add_argument("--split", choices=tuple(LIMITS), default="model")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--assembly-out", type=Path, default=None)
    parser.add_argument("--ready-file", type=Path, default=None)
    parser.add_argument("--build-sha256", type=str, default=None)
    parser.add_argument("--build-seconds", type=float, default=0.0)
    args = parser.parse_args(argv)

    if args.build_only is not None:
        if args.assembly_out is None:
            raise SystemExit("--assembly-out is required with --build-only")
        try:
            report = build_workspace(
                args.build_only.resolve(),
                args.split,
                args.assembly_out.resolve(),
                ready_file=args.ready_file,
            )
            exit_code = int(not report["ok"])
        except VerifierSetupError as exc:
            report = _verifier_error_report(args.split, str(exc))
            exit_code = EXIT_VERIFIER_ERROR
        text = json.dumps(report, indent=2) + "\n"
        if args.output is not None:
            args.output.write_text(text, encoding="utf-8")
        else:
            print(text, end="")
        return exit_code

    if args.check_only is not None:
        if args.model_mpd is None:
            raise SystemExit("--model-mpd is required with --check-only")
        try:
            report = check_assembly(
                args.check_only.resolve(),
                args.model_mpd.resolve(),
                args.split,
                build_sha256=args.build_sha256 or None,
                build_seconds=args.build_seconds,
            )
            exit_code = int(not report["valid"])
        except VerifierSetupError as exc:
            report = _verifier_error_report(args.split, str(exc))
            exit_code = EXIT_VERIFIER_ERROR
        text = json.dumps(report, indent=2) + "\n"
        if args.output is not None:
            args.output.write_text(text, encoding="utf-8")
        else:
            print(text, end="")
        return exit_code

    if args.verify_only is not None:
        try:
            report = verify_workspace(
                args.verify_only.resolve(),
                args.split,
                ready_file=args.ready_file,
            )
            exit_code = int(not report["valid"])
        except VerifierSetupError as exc:
            report = _verifier_error_report(args.split, str(exc))
            exit_code = EXIT_VERIFIER_ERROR
        text = json.dumps(report, indent=2) + "\n"
        if args.output is not None:
            args.output.write_text(text, encoding="utf-8")
        else:
            print(text, end="")
        return exit_code

    return grade()


if __name__ == "__main__":
    raise SystemExit(main())
