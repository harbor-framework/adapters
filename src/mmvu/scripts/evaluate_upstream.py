"""Run the pinned MMVU acc_evaluation.py from its checkout, recording judge failures."""

from __future__ import annotations

import asyncio
import importlib
import sys
from functools import partial
from pathlib import Path
from typing import Any
from unittest.mock import patch


async def evaluate(evaluator: Any, examples: list[dict], client: Any):
    # get_acc_async maps both a missing verdict and a genuine miss to ("", False).
    # Capture the ordered verdicts before that distinction is lost.
    method = "generate_from_openai_chat_completion_structured_format"
    generate = getattr(evaluator, method)
    verdicts = []

    async def record(**kwargs):
        outputs = await generate(**kwargs)
        verdicts.extend(outputs)
        return outputs

    with patch.object(evaluator, method, record):
        accuracy, rows = await evaluator.get_acc_async(examples, client)
    for example, row, verdict in zip(examples, rows, verdicts, strict=True):
        if row["id"] != example["id"]:
            raise ValueError("upstream changed the order of the evaluation results")
        row["judge_failed"] = verdict is None
    return accuracy, rows


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    upstream = importlib.import_module("acc_evaluation")
    evaluator = importlib.import_module("utils.eval_utils")

    with patch.object(upstream, "get_acc_async", partial(evaluate, evaluator)):
        asyncio.run(upstream.main())
