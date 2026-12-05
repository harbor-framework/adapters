"""Run the upstream VisSearch-Bench answer and process rubrics."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from openai import AsyncOpenAI

from vissearch_bench.common import load_profile
from vissearch_bench.evaluation import build_judge_messages, parse_score


async def evaluate() -> None:
    reference = json.loads(Path("/tests/reference.json").read_text(encoding="utf-8"))
    answer_path = Path("/workspace/answer.md")
    if not answer_path.is_file():
        raise FileNotFoundError("Agent did not create /workspace/answer.md")
    answer = answer_path.read_text(encoding="utf-8").strip()
    if not answer:
        raise ValueError("Agent answer is empty")

    profile_path = "/tests/judge-profile.json"
    profile = load_profile(profile_path, os.environ)
    model = profile["model"]
    client = AsyncOpenAI(
        api_key=os.environ[profile["api_key_env"]],
        base_url=profile["base_url"],
        timeout=profile["timeout"],
        max_retries=0,
    )

    row = {
        "question_en": reference["question_en"],
        "answer": reference["answer"],
        "accuracy_prompt": reference["accuracy_prompt"],
        "Process Score": reference["process_score_prompt"],
    }
    scores = {}
    for metric, prompt_key in (
        ("accuracy", "accuracy_prompt"),
        ("process_score", "Process Score"),
    ):
        messages = build_judge_messages(row, answer, prompt_key)
        response = await client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=profile["temperature"],
            max_tokens=profile["max_tokens"],
        )
        scores[metric] = parse_score(
            response.choices[0].message.content or "",
            binary=metric == "accuracy",
        )

    log_path = Path("/logs/verifier/reward.json")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(json.dumps(scores, indent=2) + "\n", encoding="utf-8")
    Path("/logs/verifier/reward.txt").write_text(
        f"{scores['accuracy']}\n", encoding="utf-8"
    )
    for metric, score in scores.items():
        print(f"{metric}: {score}")
    Path("/logs/verifier/test-output.txt").write_text(
        json.dumps(scores, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    asyncio.run(evaluate())
