"""Generate MMVU 32-frame CoT predictions, preserving failed API calls by ID."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

import openai
from compare_upstream import load_upstream

from mmvu.catalog import open_catalog
from mmvu.runtime.fetch_video import matches


def prediction(row: dict, reply: Any) -> dict:
    message = reply.choices[0].message if reply and reply.choices else None
    text = getattr(message, "content", None)
    failed = not isinstance(text, str) or bool(getattr(message, "refusal", None))
    return dict(row, response=None if failed else text, generation_failed=failed)


async def generate(args: argparse.Namespace) -> None:
    source = args.source_dir.resolve()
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
    api = load_upstream(source, "utils.api_utils")
    video = load_upstream(source, "utils.video_process")
    prepare = load_upstream(source, "utils.prepare_input")
    constants = load_upstream(source, "utils.constant")
    queries = {
        row["id"]: row
        for row in json.loads((source / "data/validation.json").read_text())
    }
    limiter = api.aiolimiter.AsyncLimiter(1, 1)
    if args.output.exists():
        raise FileExistsError(args.output)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    results = []
    async with openai.AsyncOpenAI() as client:
        for question in selected:
            row = queries[question.source_id]
            path = args.video_dir / question.video.path
            if not matches(path, question.video.sha256, question.video.size):
                raise ValueError(f"missing or mismatched video: {path}")
            frames, _ = video.read_video(str(path), 32)
            text, _ = prepare.prepare_qa_text_input(
                args.model, row, constants.COT_PROMPT
            )
            content = [
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{f}"},
                }
                for f in frames
            ]
            reply = await api._throttled_openai_chat_completion_acreate(
                client,
                model=args.model,
                messages=[{"role": "user", "content": [*content, text]}],
                max_tokens=constants.MAX_TOKENS,
                temperature=constants.GENERATION_TEMPERATURE,
                top_p=1.0,
                limiter=limiter,
            )
            results.append(prediction(row, reply))
            temporary = args.output.with_suffix(".tmp")
            temporary.write_text(json.dumps(results, indent=2) + "\n")
            temporary.replace(args.output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source-dir", "dataset", "video-dir", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--model", required=True)
    asyncio.run(generate(parser.parse_args()))
