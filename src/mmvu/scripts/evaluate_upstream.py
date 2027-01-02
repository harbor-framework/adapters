"""Evaluate saved answers through pinned get_acc_async, resuming only failed calls."""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import os
import sys
import tempfile
from contextlib import chdir
from pathlib import Path
from typing import Any
from unittest.mock import patch

import openai
from checkpoint import Checkpoint, checkpoint, digest, write_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mmvu.catalog import open_catalog
from mmvu.runtime import mmvu_verify as verifier


async def evaluate(
    evaluator: Any,
    examples: list[dict],
    client: Any,
    model: str = verifier.DEFAULT_JUDGE_MODEL,
    *,
    state: Checkpoint | None = None,
    workers: int = 4,
):
    answered = [
        x
        for x in examples
        if x.get("generation_failed", False) is False
        and isinstance(x.get("response"), str)
        and x["response"].strip()
        and len(x["response"].encode()) <= verifier.MAX_RESPONSE_BYTES
    ]
    errors: dict[str, str | None] = {}

    async def record(*, messages, structured_format, **kwargs):
        if kwargs["max_tokens"] != verifier.JUDGE_PARAMETERS["max_completion_tokens"]:
            raise ValueError("upstream judge budget changed")
        gate = asyncio.Semaphore(workers)
        fatal = []

        async def one(example, message):
            key = example["id"]
            saved: dict[str, Any] | None = state.get(key) if state else None
            async with gate:
                if not saved or saved["error"] == "judge_error":
                    if fatal:
                        return None
                    try:
                        verdict = await asyncio.to_thread(
                            verifier.openai_judge,
                            client,
                            model,
                            message,
                            structured_format,
                        )
                        saved = {"error": None, "verdict": verdict}
                    except verifier.ConfigurationError as exc:
                        fatal.append(f"{key}: {exc}")
                        return None
                    except verifier.VerdictError as exc:
                        saved = {"error": str(exc)}
                    except verifier.JudgeError as exc:
                        saved = {"error": "judge_error", "detail": str(exc)}
                    if state:
                        state.save(key, saved)
                errors[key] = saved["error"]
                return None if saved["error"] else structured_format(**saved["verdict"])

        outputs = await asyncio.gather(
            *(one(x, msg) for x, msg in zip(answered, messages, strict=True))
        )
        if fatal:
            raise verifier.ConfigurationError(fatal[0])
        return outputs

    method = "generate_from_openai_chat_completion_structured_format"
    with patch.object(evaluator, method, record):
        _, results = (
            await evaluator.get_acc_async(answered, client) if answered else (0, [])
        )
    by_id = {}
    for example, row in zip(answered, results, strict=True):
        if row["id"] != example["id"]:
            raise ValueError("upstream changed the order of the evaluation results")
        error = errors[row["id"]]
        by_id[row["id"]] = dict(row, judge_failed=error is not None, judge_error=error)
    rows = []
    for example in examples:
        row = by_id.get(
            example["id"],
            {"id": example["id"], "response": example.get("response"), "correct": None},
        )
        for field in (
            "generation_failed",
            "generation_error",
            "finish_reason",
            "agent_model",
            "round",
            "frames",
            "prompt",
        ):
            if field in example:
                row[field] = example[field]
        if (
            isinstance(row["response"], str)
            and len(row["response"].encode()) > verifier.MAX_RESPONSE_BYTES
        ):
            row.update(
                correct=False, judge_failed=False, judge_error="invalid_submission"
            )
        rows.append(
            dict(
                row,
                judge_model=model,
                judge_endpoint=verifier.endpoint(str(client.base_url))
                if client
                else verifier.judge_url(),
            )
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=Path.cwd())
    parser.add_argument("--output_dir", type=Path, required=True)
    parser.add_argument("--eval_dir", type=Path, required=True)
    parser.add_argument("--judge-model", default=verifier.DEFAULT_JUDGE_MODEL)
    parser.add_argument("--round", required=True)
    parser.add_argument("--controls", action="store_true")
    parser.add_argument("--terminal-as-zero", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    key = os.getenv("MMVU_JUDGE_API_KEY", "").strip()
    if not key or not 1 <= args.workers <= 32:
        parser.error("set MMVU_JUDGE_API_KEY and use 1-32 workers")
    source = args.source_dir.resolve()
    open_catalog(source)
    sys.path.insert(0, str(source))
    evaluator = importlib.import_module("utils.eval_utils")
    target = args.eval_dir.resolve() / args.output_dir.resolve().name
    if target.is_relative_to(source):
        parser.error("keep outputs outside the pinned checkout")
    batches = {}
    for path in sorted(args.output_dir.glob("*.json")):
        examples = json.loads(path.read_text())
        if not examples or len({x["id"] for x in examples}) != len(examples):
            parser.error(f"empty or duplicate IDs in {path}")
        for x in examples:
            if (
                (
                    not args.controls
                    and (
                        x.get("round") != args.round
                        or x.get("generation_failed") is not False
                        or x.get("terminal_as_zero") is not args.terminal_as_zero
                        or not x.get("agent_model")
                    )
                )
                or (args.controls and ("round" in x or args.terminal_as_zero))
                or x.get("generation_failed", False) is not False
                or not isinstance(x.get("response"), str)
                or (
                    not x["response"].strip()
                    and (
                        x.get("generation_failed") is not False
                        or (
                            x.get("finish_reason") != "stop"
                            and not (
                                args.terminal_as_zero
                                and x.get("generation_error")
                                in {"refused", "empty_length"}
                            )
                        )
                    )
                )
            ):
                parser.error(f"{path}: failed, unverified or wrong round: {x['id']}")
            evaluator.prepare_evaluation_message(x, x["response"])
        batches[path.name] = examples
    if not batches:
        parser.error("no prediction files")
    # Upstream writes cache/evaluation_messages.json relative to cwd.
    with (
        openai.OpenAI(
            api_key=key,
            base_url=verifier.judge_url(),
            max_retries=0,
            timeout=verifier.REQUEST_TIMEOUT_SEC,
        ) as client,
        tempfile.TemporaryDirectory() as tmp,
        chdir(tmp),
    ):
        for name, examples in batches.items():
            output = target / name
            config = {
                "model": args.judge_model,
                "endpoint": verifier.endpoint(str(client.base_url)),
                "round": args.round,
                "parameters": verifier.JUDGE_PARAMETERS,
                "inputs": digest(examples),
                "terminal_as_zero": args.terminal_as_zero,
                "controls": args.controls,
            }
            with checkpoint(output, config, args.resume) as state:
                rows = asyncio.run(
                    evaluate(
                        evaluator,
                        examples,
                        client,
                        args.judge_model,
                        state=state,
                        workers=args.workers,
                    )
                )
                for row in rows:
                    row.update(
                        terminal_as_zero=args.terminal_as_zero, controls=args.controls
                    )
                    if args.terminal_as_zero and row.get("judge_error") in {
                        "refused",
                        "truncated",
                    }:
                        row.update(judge_failed=False, correct=False)
                failures = {
                    r["id"]: r["judge_error"]
                    for r in rows
                    if r.get("judge_failed")
                    and not (
                        args.controls
                        and r.get("judge_error") in {"refused", "truncated"}
                    )
                }
                if failures:
                    raise ValueError(f"unresolved verdicts: {failures}")
                write_json(output, rows)


if __name__ == "__main__":
    main()
