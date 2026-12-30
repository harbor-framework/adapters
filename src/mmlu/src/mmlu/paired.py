"""Compare the CSV chat reference with the shipped Harbor instruction, one pair at a time."""

import argparse
import asyncio
import csv
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import urlsplit
from uuid import uuid4

from harbor.agents.base import BaseAgent
from harbor.models.trial.config import TrialConfig
from harbor.trial.trial import Trial

from . import original
from .acceptance import load_tasks, read_artifact
from .adapter import ANSWER_PATH

SETTINGS = dict(model="gpt-5.6-luna", temperature=0, max_completion_tokens=1024, reasoning_effort="low")


def request(prompt):
    return {**SETTINGS, "messages": [{"role": "user", "content": prompt}]}


def reference(item):
    return request(original.prompt(item))


def canonical(body):
    return json.dumps(body, sort_keys=True).encode()


def validate_task(task, item):
    instruction = (task / "instruction.md").read_bytes().decode()
    if instruction != item.instruction or (task / "tests/gold.txt").read_bytes() != (item.gold + "\n").encode():
        raise ValueError(f"Panel differs from the pinned source: {item.name}")
    return instruction


def audit(path, items, panel):
    """Check the published complete round and partial prefix against the live request builders."""
    expected = {(str(r), item.name): item for r, subset in [(1, items), (2, items[:207])] for item in subset}
    totals = {"1": [0, 0], "2": [0, 0]}
    recoveries = 0
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream, strict=True))
    for row in rows:
        number = row["round"]
        item = expected.pop((number, row["task_id"]), None)
        if item is None:
            raise ValueError("Unexpected or duplicate audit row")
        if row["grading"] == "offline_recovery" and number == "2":
            recoveries += 1
        elif row["grading"] != "native":
            raise ValueError("Unexpected grading provenance")
        direct = request(validate_task(panel / item.name, item))
        for i, (side, body) in enumerate([("original", reference(item)), ("direct", direct)]):
            if sha256(canonical(body)).hexdigest() != row[side + "_request_sha256"]:
                raise ValueError(f"Request mismatch: {number}/{item.name}/{side}")
            answer = row[side + "_answer"]
            reward = original.score(answer, item.gold)
            if answer not in ("", "A", "B", "C", "D") or row[side + "_reward"] != str(reward):
                raise ValueError(f"Score mismatch: {number}/{item.name}/{side}")
            totals[number][i] += reward
    if expected:
        raise ValueError("Missing audit rows")
    print(f"Matched both request hashes for {len(rows)} pairs")
    print(f"Reference and direct correct, round 1 ({len(items)}):", *totals["1"])
    print(f"Partial round 2 ({len(rows) - len(items)}, including {recoveries} offline recoveries):", *totals["2"])


def endpoint():
    url = urlsplit(os.environ["MMLU_CHAT_URL"])
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.query
            or url.fragment or not url.path.endswith("/chat/completions")):
        raise ValueError("Set MMLU_CHAT_URL to the full HTTPS chat completions endpoint")
    if not os.environ.get("MMLU_API_KEY"):
        raise ValueError("Set MMLU_API_KEY for live requests")
    return url


def send(body):
    url = endpoint()
    connection = HTTPSConnection(url.hostname, url.port, timeout=120)
    try:
        connection.request("POST", url.path, body, {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + os.environ["MMLU_API_KEY"],
        })
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Chat request failed with HTTP {response.status}")
        return response.read()
    finally:
        connection.close()


def completion(folder, body):
    """Record before sending. An uncertain request must be reconciled manually."""
    folder.mkdir(parents=True, exist_ok=True)
    request_path, response_path = folder / "request.json", folder / "response.json"
    data = canonical(body)
    if response_path.exists() and not request_path.exists():
        raise RuntimeError(f"Unmatched response at {folder}")
    if request_path.exists():
        if request_path.read_bytes() != data or not response_path.is_file():
            raise RuntimeError(f"Changed or unfinished request at {folder}")
    else:
        with request_path.open("xb") as stream:
            stream.write(data)
        raw = send(data)
        with response_path.open("xb") as stream:
            stream.write(raw)
    reply = json.loads(response_path.read_bytes())
    if reply["model"] != body["model"]:
        raise ValueError("Unexpected response model")
    choice, = reply["choices"]
    text = choice["message"].get("content")
    if text is not None and not isinstance(text, str):
        raise ValueError("Expected a text completion")
    return text or ""


class InstructionAgent(BaseAgent):
    @staticmethod
    def name():
        return "mmlu-live-instruction"

    def version(self):
        return "1.1.0"

    def __init__(self, *, folder, instruction_sha256, **kwargs):
        super().__init__(**kwargs)
        self.folder = Path(folder)
        self.instruction_sha256 = instruction_sha256

    async def setup(self, environment):
        pass

    async def run(self, instruction, environment, context):
        if sha256(instruction.encode()).hexdigest() != self.instruction_sha256:
            raise ValueError("Harbor instruction differs from instruction.md")
        reply = await asyncio.to_thread(completion, self.folder, request(instruction))
        answer = self.folder / "answer.txt"
        answer.write_bytes(reply.encode())
        await environment.upload_file(answer, ANSWER_PATH)


async def pair(item, task, folder):
    instruction = validate_task(task, item)
    baseline = await asyncio.to_thread(completion, folder / "original", reference(item))
    config = TrialConfig(
        task={"path": task}, trials_dir=folder, trial_name="mmlu-" + uuid4().hex[:12],
        agent={"import_path": "mmlu.paired:InstructionAgent", "model_name": "openai/" + SETTINGS["model"],
               "kwargs": {"folder": str(folder / "direct"),
                          "instruction_sha256": sha256(instruction.encode()).hexdigest()}},
        environment={"type": "docker", "delete": True},
    )
    result = await (await Trial.create(config)).run()
    if result.exception_info or result.verifier_environment_mode != "separate":
        raise RuntimeError(f"Check Harbor trial {result.trial_name} before resuming")
    submitted = read_artifact(folder / result.trial_name)
    reward = result.verifier_result.rewards["reward"]
    if (submitted != (folder / "direct/answer.txt").read_bytes()
            or reward != original.score(submitted.decode(), item.gold)):
        raise ValueError(f"Submission or verifier mismatch: {item.name}")
    return {"original": original.score(baseline, item.gold), "direct": reward, "trial": result.trial_name}


async def run(items, panel, output, manifest):
    subprocess.run(["docker", "info"], check=True, stdout=subprocess.DEVNULL)
    output.mkdir(parents=True, exist_ok=True)
    plan = canonical(dict(settings=SETTINGS, endpoint=endpoint().geturl(),
                          manifest=manifest, tasks=[item.name for item in items]))
    plan_path = output / "plan.json"
    if not plan_path.exists():
        if any(output.iterdir()):
            raise ValueError("Choose a new output directory")
        with plan_path.open("xb") as stream:
            stream.write(plan)
    if plan_path.read_bytes() != plan:
        raise ValueError("Run configuration changed")
    totals = {"original": 0, "direct": 0}
    for index, item in enumerate(items, 1):
        folder = output / item.name
        path = folder / "scores.json"
        if not path.exists():
            scores = await pair(item, panel / item.name, folder)
            with path.open("xb") as stream:
                stream.write(canonical(scores))
        scores = json.loads(path.read_bytes())
        for side in totals:
            totals[side] += scores[side]
        print(f"{index}/{len(items)}", item.name, totals, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--panel", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", type=Path, help="Offline check of the published paired-scores.csv")
    mode.add_argument("--live", type=Path, help="Paid run directory, reuse only to resume this run")
    parser.add_argument("--limit", type=int, choices=[*range(5, 11), 570], default=5)
    args = parser.parse_args()
    items = original.panel(args.source)
    if args.audit:
        audit(args.audit, items, args.panel)
        return
    os.umask(0o077)
    # Spread the pilot across subjects. Full rounds keep the frozen order.
    if args.limit < len(items):
        items = [items[i * len(items) // args.limit] for i in range(args.limit)]
    _, manifest = load_tasks(args.panel, args.source, [item.name for item in items])
    for item in items:
        validate_task(args.panel / item.name, item)
    asyncio.run(run(items, args.panel.resolve(), args.live.resolve(), manifest))


if __name__ == "__main__":
    main()
