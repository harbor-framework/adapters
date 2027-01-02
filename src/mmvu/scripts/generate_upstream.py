"""Generate MMVU 32-frame CoT answers and retain the outcome of every request."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Any

import openai
from checkpoint import checkpoint, digest, write_json
from compare_upstream import load_upstream

from mmvu.catalog import open_catalog
from mmvu.runtime.fetch_video import matches
from mmvu.runtime.mmvu_verify import endpoint


def prediction(row: dict, reply: Any) -> dict:
    choice = reply.choices[0] if reply and reply.choices else None
    message = getattr(choice, "message", None)
    text = getattr(message, "content", None)
    finish = getattr(choice, "finish_reason", None)
    error = None
    if getattr(message, "refusal", None) or finish == "content_filter":
        error = "refused"
    elif (
        finish == "stop"
        and message is not None
        and text is None
        and not getattr(message, "tool_calls", None)
    ):
        text = ""
    elif finish == "length" and not (isinstance(text, str) and text.strip()):
        error = "empty_length"
    elif not isinstance(text, str) or finish not in {"stop", "length"}:
        error = "invalid_reply"
    return dict(
        row,
        response=text,
        finish_reason=finish,
        generation_failed=bool(error),
        generation_error=error,
    )


async def generate(args: argparse.Namespace) -> None:
    source = args.source_dir.resolve()
    if args.output.resolve().is_relative_to(source):
        raise ValueError("keep outputs outside the pinned checkout")
    catalog = open_catalog(source)
    manifest = json.loads((args.dataset / "manifest.json").read_text())
    options = manifest["identity"]["options"]
    if (
        options["prompt"] != "cot"
        or options["frames"] != 32
        or options["judge"] != "openai"
    ):
        raise ValueError("expected a 32-frame CoT dataset with a real judge")
    selected = [q for q in catalog.questions if q.harbor_id in manifest["tasks"]]
    if not selected or len(selected) != len(manifest["tasks"]):
        raise ValueError("dataset IDs do not match upstream")
    video = load_upstream(source, "utils.video_process")
    prepare = load_upstream(source, "utils.prepare_input")
    constants = load_upstream(source, "utils.constant")
    queries = {
        row["id"]: row
        for row in json.loads((source / "data/validation.json").read_text())
    }
    params: dict[str, Any] = {
        "model": args.model,
        "max_tokens": constants.MAX_TOKENS,
        "temperature": constants.GENERATION_TEMPERATURE,
        "top_p": 1.0,
        "n": 1,
    }
    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise ValueError("missing video model credentials")
    async with openai.AsyncOpenAI() as client:
        config = {
            "round": args.round,
            "endpoint": endpoint(str(client.base_url)),
            "parameters": params,
            "source": manifest["identity"]["source_commit"],
            "dataset": digest([(q.source_id, q.video.sha256) for q in selected]),
            "frames": 32,
            "prompt": "cot",
        }
        with checkpoint(args.output, config, args.resume) as state:
            rows = []
            for question in selected:
                key = question.source_id
                saved = state.get(key)
                if saved and saved["generation_error"] not in {
                    "invalid_reply",
                    "transport",
                }:
                    rows.append(saved)
                    continue
                row = queries[key]
                path = args.video_dir / question.video.path
                if not matches(path, question.video.sha256, question.video.size):
                    raise ValueError(f"missing or mismatched video: {path}")
                frames, _ = video.read_video(str(path), 32)
                text, _ = prepare.prepare_qa_text_input(
                    args.model, row, constants.COT_PROMPT
                )
                content: list[Any] = [
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{f}"},
                    }
                    for f in frames
                ]
                # Use the same payload directly. Upstream's helper swallows HTTP errors.
                try:
                    reply = await client.chat.completions.create(
                        messages=[{"role": "user", "content": [*content, text]}],
                        **params,
                    )
                    result = prediction(row, reply)
                except openai.OpenAIError as exc:
                    result = prediction(row, None)
                    if getattr(exc, "code", None) in {
                        "content_filter",
                        "content_policy_violation",
                    }:
                        result["generation_error"] = "refused"
                    else:
                        result.update(
                            generation_error="transport", error_type=type(exc).__name__
                        )
                        state.save(key, result)
                        raise RuntimeError(
                            f"{key}: {type(exc).__name__}, fix before --resume"
                        ) from None
                state.save(key, result)
                rows.append(result)
            terminal = options["terminal_as_zero"]
            if terminal:
                for row in rows:
                    if row["generation_error"] in {"refused", "empty_length"}:
                        row.update(generation_failed=False, response="")
            failed = [x["id"] for x in rows if x["generation_failed"]]
            if failed:
                raise ValueError(
                    f"unresolved generations: {failed}. Inspect checkpoint before resuming"
                )
            write_json(
                args.output,
                [
                    dict(
                        row,
                        round=args.round,
                        agent_model=args.model,
                        terminal_as_zero=terminal,
                        frames=32,
                        prompt="cot",
                    )
                    for row in rows
                ],
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source-dir", "dataset", "video-dir", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--round", required=True)
    parser.add_argument("--resume", action="store_true")
    asyncio.run(generate(parser.parse_args()))
