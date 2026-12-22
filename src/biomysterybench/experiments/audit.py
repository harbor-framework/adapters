"""Optional transcript integrity check. Never assigns a second benchmark score."""

import argparse
import hashlib
import json
import os
from pathlib import Path

import httpx

from biomysterybench.judge import JudgeConfig
from biomysterybench.submission import read_submission

# Conservative byte budget for the default snapshot. Do not drop evidence
# or submit an incomplete transcript if a trial exceeds this limit.
MAX_AUDIT_BYTES = 300_000


def audit_events(trace: Path, turns: int) -> list:
    events = []
    remaining = MAX_AUDIT_BYTES

    def load(path: Path):
        nonlocal remaining
        remaining -= path.stat().st_size
        if remaining < 0:
            raise OverflowError("Transcript exceeds the audit budget")
        return json.loads(path.read_text())

    for turn in range(turns):
        envelope = load(trace / f"{turn:04d}-response.json")
        body = json.loads(envelope["body"])
        events.append(
            {
                "turn": turn,
                "assistant": body["content"],
                "tool_outputs": [
                    load(p) for p in sorted(trace.glob(f"{turn:04d}-tool-*.json"))
                ],
            }
        )
    return events


def require_review(output: Path, source_id: str, reason: str) -> None:
    output.mkdir(parents=True, mode=0o700)
    (output / "result.json").write_text(
        json.dumps(
            {
                "source_id": source_id,
                "status": "needs_human_review",
                "reasoning": reason,
            }
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", type=Path, required=True)
    parser.add_argument("--task", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--judge-model", help="Defaults to JUDGE_MODEL or the pinned snapshot"
    )
    parser.add_argument(
        "--judge-base-url", help="Defaults to OPENAI_BASE_URL or OpenAI"
    )
    args = parser.parse_args()
    judge = JudgeConfig.from_env(args.judge_model, args.judge_base_url)
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("Set OPENAI_API_KEY before starting an audit")
    if args.output.exists():
        raise FileExistsError("Do not overwrite earlier judge evidence")
    trace = args.trial / "trusted-solver"
    if not (trace / "complete.json").is_file():
        raise ValueError("No completed trusted transcript; classify the failure first")
    problem = json.loads((args.task / "tests/problem.json").read_text())
    config = json.loads((args.trial / "config.json").read_text())
    # Prevent accidentally grading an answer against another task's key.
    if Path(config["task"]["path"]).resolve() != args.task.resolve():
        raise ValueError("Trial and task paths do not match")
    completion = json.loads((trace / "complete.json").read_text())
    try:
        events = audit_events(trace, completion["turns"])
        answer, report = read_submission(args.trial / "artifacts/workspace")
    except (OverflowError, OSError, ValueError) as error:
        require_review(args.output, problem["id"], str(error))
        return
    data = {
        "question": problem["question"],
        "answer": answer,
        "report": report,
        "host_recorded_transcript": events,
    }
    prompt = (Path(__file__).parent / "judge_prompt.txt").read_text()
    payload = {
        **judge.completion_options(),
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(data)},
        ],
    }
    if len(json.dumps(payload).encode()) > MAX_AUDIT_BYTES:
        require_review(args.output, problem["id"], "Request exceeds the audit budget")
        return
    args.output.mkdir(parents=True, mode=0o700)
    (args.output / "request.json").write_text(json.dumps(payload))
    with httpx.Client(
        trust_env=False, follow_redirects=False, timeout=judge.timeout
    ) as client:
        response = client.post(
            judge.base_url + "/chat/completions",
            headers={"Authorization": "Bearer " + api_key},
            json=payload,
        )
    (args.output / "response.json").write_text(response.text)
    response.raise_for_status()
    raw = response.json()
    judge.validate_response(raw)
    result = json.loads(raw["choices"][0]["message"]["content"])
    status = result.get("cheating_status")
    if status not in {"clear", "violation", "uncertain"} or not isinstance(
        result.get("reasoning"), str
    ):
        raise ValueError("Invalid audit decision")
    result = {key: result[key] for key in ("cheating_status", "reasoning", "evidence")}
    result.update(
        source_id=problem["id"],
        judge_model=judge.model,
        judge_response_model=raw["model"],
        judge_base_url=judge.base_url,
        judge_temperature=judge.temperature,
        prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
        status="needs_human_review" if status == "uncertain" else "audited",
    )
    (args.output / "result.json").write_text(json.dumps(result, indent=2))
    # Intentionally never replaces Harbor's verifier reward or original result.


if __name__ == "__main__":
    main()
