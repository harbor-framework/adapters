#!/usr/bin/env python3
"""Compare this adapter with the original MMVU code. No model is called.

* ``prompts``: the question text of every request, for both prompt styles;
* ``judge``: every judge message, plus the parameters of the judge request;
* ``frames``: decoded frame count, indices, and JPEG bytes of every video;
* ``history``: replay the published GPT-4o verdicts through this verifier.
  The verdicts are upstream's; the replay checks plumbing, not the judge. This
  verifier scores an empty response 0, while the published judge often marked
  one correct, so those rows are counted apart.

Run from the adapter directory, for example::

    uv run --with aiohttp --with aiolimiter --with anthropic --with requests \
        --with tqdm python scripts/compare_upstream.py \
        --source-dir MMVU --video-dir data --results-dir evaluation-results
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import concurrent.futures
import contextlib
import hashlib
import importlib
import importlib.util
import io
import json
import os
import platform
import sys
import tempfile
import types
from pathlib import Path
from typing import Any
from unittest import mock

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mmvu.catalog import open_catalog
from mmvu.runtime import extract_frames, mmvu_verify


def load_upstream(source: Path, name: str) -> Any:
    """Import an upstream module. Only the unused Gemini SDK is stubbed."""
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))
    google = sys.modules.setdefault("google", types.ModuleType("google"))
    stub = sys.modules.setdefault(
        "google.generativeai", types.ModuleType("google.generativeai")
    )
    google.generativeai = stub  # ty: ignore[missing-attribute]
    sys.dont_write_bytecode = True
    return importlib.import_module(name)


def compare_prompts(source: Path) -> dict[str, Any]:
    prepare_input = load_upstream(source, "utils.prepare_input")
    constant = load_upstream(source, "utils.constant")
    catalog = open_catalog(source)
    rows = json.loads((source / "data/validation.json").read_text("utf-8"))
    different = []
    styles = {"cot": constant.COT_PROMPT, "direct-output": constant.DO_PROMPT}
    with tempfile.TemporaryDirectory() as scratch, contextlib.chdir(scratch):
        for style, templates in styles.items():
            for row, question in zip(rows, catalog.questions, strict=True):
                _, text = prepare_input.prepare_qa_text_input("gpt-4o", row, templates)
                if text != catalog.render_prompt(question, style):
                    different.append([style, row["id"]])
    return {"compared": 2 * len(rows), "different": different}


class RecordingClient:
    """Stands in for an OpenAI client and keeps the request arguments."""

    def __init__(self, parsed: Any, asynchronous: bool) -> None:
        self.requests: list[dict[str, Any]] = []
        message = types.SimpleNamespace(parsed=parsed)
        reply = types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)])

        def parse(**arguments: Any) -> Any:
            self.requests.append(arguments)
            return reply

        async def parse_async(**arguments: Any) -> Any:
            return parse(**arguments)

        completions = types.SimpleNamespace(
            parse=parse_async if asynchronous else parse
        )
        self.beta = types.SimpleNamespace(
            chat=types.SimpleNamespace(completions=completions)
        )


def migrated_judge(source: Path) -> Any:
    """Import the judge module exactly as it is written into each task."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch, "upstream_judge.py")
        path.write_text(open_catalog(source).judge_source, encoding="utf-8")
        spec = importlib.util.spec_from_file_location("upstream_judge", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def compare_judge(source: Path) -> dict[str, Any]:
    original = load_upstream(source, "utils.eval_utils")
    migrated = migrated_judge(source)
    rows = json.loads((source / "data/validation.json").read_text("utf-8"))
    questions = open_catalog(source).questions
    response = "Reasoning.\nTherefore, the final answer is: 'B' {x} $y"
    different = [
        row["id"]
        for row, question in zip(rows, questions, strict=True)
        if original.prepare_evaluation_message(row, response)
        != migrated.prepare_evaluation_message(question.judge_record, response)
    ]

    client = RecordingClient(
        original.EvaluationOutput(extracted_answer="B", correct=True),
        asynchronous=True,
    )
    row = {**rows[1], "response": response}
    with (
        tempfile.TemporaryDirectory() as scratch,
        contextlib.chdir(scratch),
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        asyncio.run(original.get_acc_async([row], client))
    output_format = migrated.EvaluationOutput
    ours = RecordingClient(
        output_format(extracted_answer="B", correct=True), asynchronous=False
    )
    mmvu_verify.openai_judge(
        ours,
        mmvu_verify.DEFAULT_JUDGE_MODEL,
        migrated.prepare_evaluation_message(questions[1].judge_record, response),
        output_format,
    )

    def normalized(request: dict[str, Any]) -> dict[str, Any]:
        schema = request["response_format"].model_json_schema()
        return {**request, "response_format": schema}

    left, right = normalized(client.requests[0]), normalized(ours.requests[0])
    # Keep upstream transport independent. Permit exactly the two migration deltas.
    if left.pop("model") != "gpt-4o":
        raise ValueError("upstream judge changed")
    left["model"] = mmvu_verify.DEFAULT_JUDGE_MODEL
    left["max_completion_tokens"] = left.pop("max_tokens")
    return {
        "compared": len(rows),
        "different": different,
        "request_equal": left == right,
        "request": {key: value for key, value in left.items() if key != "messages"},
    }


def _compare_video(job: tuple[str, str, int]) -> dict[str, Any]:
    source, path, total = job
    read_video = load_upstream(Path(source), "utils.video_process").read_video
    try:
        original = [base64.b64decode(item) for item in read_video(path, total)[0]]
        decoded, indices, migrated = extract_frames.sample_frames(Path(path), total)
    except (RuntimeError, ValueError, OSError, IndexError, cv2.error) as exc:
        return {"equal": False, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "equal": original == migrated,
        "decoded": decoded,
        "repeated": len(indices) - len(set(indices)),
        "sha256": hashlib.sha256(b"".join(migrated)).hexdigest(),
    }


def compare_frames(
    source: Path, videos: Path, total: int, workers: int
) -> dict[str, Any]:
    paths = sorted({q.video.path for q in open_catalog(source).questions})
    jobs = [(str(source), str(videos / path), total) for path in paths]
    with concurrent.futures.ProcessPoolExecutor(workers) as pool:
        results = dict(zip(paths, pool.map(_compare_video, jobs), strict=True))
    return {
        "platform": platform.platform(),
        "frames": total,
        "compared": len(results),
        "different": [path for path, row in results.items() if not row["equal"]],
        "short_videos": [p for p, row in results.items() if row.get("repeated")],
        "videos": results,
    }


def replay_history(source: Path, results_dir: Path) -> dict[str, Any]:
    questions = {q.source_id: q for q in open_catalog(source).questions}
    files, replayed, mock_agree, mock_total = {}, 0, 0, 0
    without_verdicts = []
    with tempfile.TemporaryDirectory() as temporary:
        response_path, logs = Path(temporary, "response.txt"), Path(temporary, "logs")
        for path in sorted(results_dir.glob("*_evaluation_output/*.json")):
            rows = json.loads(path.read_text("utf-8"))
            if not all("correct" in row for row in rows):
                without_verdicts.append(path.relative_to(results_dir).as_posix())
                continue
            rewards, unmatched, empty, empty_correct = [], 0, 0, 0
            for row in rows:
                question = questions[row["id"]]
                if question.answer != row["ground_truth_answer"]:
                    unmatched += 1
                record = question.judge_record
                text = row["response"] or ""
                response_path.write_text(text, encoding="utf-8")
                verdict = {k: row[k] for k in ("extracted_answer", "correct")}
                with (
                    mock.patch.dict(os.environ, {"MMVU_JUDGE_MODE": "mock"}),
                    mock.patch.object(
                        mmvu_verify, "judge", return_value=(verdict, "replay")
                    ),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    if mmvu_verify.verify(record, response_path, logs):
                        raise RuntimeError("the replay cannot fail")
                reward = json.loads((logs / "reward.json").read_text("utf-8"))["reward"]
                rewards.append(reward)
                if not text.strip():
                    empty += 1
                    empty_correct += bool(row["correct"])
                if question.question_type == "multiple-choice" and text.strip():
                    mock_total += 1
                    mocked = mmvu_verify.mock_judge(record, text)
                    mock_agree += mocked["correct"] == row["correct"]
                replayed += 1
            published = sum(bool(row["correct"]) for row in rows)
            files[path.relative_to(results_dir).as_posix()] = {
                "rows": len(rows),
                "published_correct": published,
                "replayed_correct": int(sum(rewards)),
                "empty_responses": empty,
                "empty_responses_judged_correct": empty_correct,
                "changed_ground_truth": unmatched,
            }
    return {
        "note": "Published verdicts replayed; no judge was called.",
        "replayed": replayed,
        "published_without_verdicts": without_verdicts,
        "files": files,
        "different": [
            name
            for name, row in files.items()
            if row["published_correct"]
            != row["replayed_correct"] + row["empty_responses_judged_correct"]
        ],
        "mock_judge_agreement_on_multiple_choice": [mock_agree, mock_total],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--video-dir", type=Path)
    parser.add_argument("--results-dir", type=Path)
    parser.add_argument("--frames", type=int, default=32)
    parser.add_argument(
        "--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2)
    )
    parser.add_argument("--skip-text", action="store_true", help="compare only frames")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    source = args.source_dir.resolve()
    report: dict[str, Any] = {}
    if not args.skip_text:
        report["prompts"] = compare_prompts(source)
        report["judge"] = compare_judge(source)
    if args.video_dir:
        report["frames"] = compare_frames(
            source, args.video_dir.resolve(), args.frames, args.workers
        )
    if args.results_dir:
        report["history"] = replay_history(source, args.results_dir.resolve())
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    failed = False
    for name, section in report.items():
        bad = bool(section["different"]) or section.get("request_equal") is False
        failed |= bad
        count = section.get("compared", section.get("replayed"))
        print(f"{name}: compared={count} different={section['different'][:10]}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
