"""Run pinned MMVU get_acc_async with the same structured judge as Harbor."""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import os
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

import openai

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mmvu.runtime import mmvu_verify as verifier


async def evaluate(
    evaluator: Any,
    examples: list[dict],
    client: Any,
    model: str = verifier.DEFAULT_JUDGE_MODEL,
):
    """Keep upstream prompts, schema and scoring. Replace only judge transport."""
    errors: list[str | None] = []

    async def record(*, messages, structured_format, **kwargs):
        if kwargs["max_tokens"] != verifier.JUDGE_PARAMETERS["max_completion_tokens"]:
            raise ValueError("upstream judge budget changed")
        outputs = []
        for message in messages:
            try:
                result = await asyncio.to_thread(
                    verifier.openai_judge, client, model, message, structured_format
                )
            except verifier.JudgeError as exc:
                errors.append(
                    str(exc)
                    if isinstance(exc, verifier.VerdictError)
                    else "judge_error"
                )
                outputs.append(None)
            else:
                outputs.append(structured_format(**result))
                errors.append(None)
        return outputs

    # Do not spend judge calls on generation failures or empty answers.
    answered = [
        x
        for x in examples
        if x.get("generation_failed", False) is False
        and isinstance(x.get("response"), str)
        and x["response"].strip()
    ]
    method = "generate_from_openai_chat_completion_structured_format"
    with patch.object(evaluator, method, record):
        _, results = (
            await evaluator.get_acc_async(answered, client) if answered else (0, [])
        )
    by_id = {}
    for example, row, error in zip(answered, results, errors, strict=True):
        if row["id"] != example["id"]:
            raise ValueError("upstream changed the order of the evaluation results")
        by_id[row["id"]] = dict(row, judge_failed=error is not None, judge_error=error)
    rows = []
    for example in examples:
        row = by_id.get(
            example["id"],
            {"id": example["id"], "response": example.get("response"), "correct": None},
        )
        if "generation_failed" in example:
            row["generation_failed"] = example["generation_failed"]
        rows.append(dict(row, judge_model=model))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output_dir", type=Path, required=True)
    parser.add_argument("--eval_dir", type=Path, required=True)
    parser.add_argument("--judge-model", default=verifier.DEFAULT_JUDGE_MODEL)
    args = parser.parse_args()
    sys.path.insert(0, str(Path.cwd()))
    evaluator = importlib.import_module("utils.eval_utils")
    files = sorted(args.output_dir.glob("*.json"))
    if not files:
        parser.error("no prediction files")
    target = args.eval_dir / args.output_dir.name
    target.mkdir(parents=True, exist_ok=False)
    with openai.OpenAI(
        api_key=os.environ["MMVU_JUDGE_API_KEY"],
        base_url=os.getenv("MMVU_JUDGE_BASE_URL") or "https://api.openai.com/v1",
        max_retries=0,
        timeout=verifier.REQUEST_TIMEOUT_SEC,
    ) as client:
        for path in files:
            examples = json.loads(path.read_text())
            if len({x["id"] for x in examples}) != len(examples):
                raise ValueError(f"duplicate IDs in {path}")
            rows = asyncio.run(evaluate(evaluator, examples, client, args.judge_model))
            (target / path.name).write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
