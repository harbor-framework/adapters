"""Reproduce the modified zero-shot baseline directly from the pinned test CSVs."""

import argparse
import json
from pathlib import Path

from .adapter import PINNED_TEST_DIGEST, dataset_digest, read_source

MODEL = "gpt-4.1-mini-2025-04-14"
PANEL = Path(__file__).with_name("parity-ids.txt")


def prompt(example):
    choices = "\n".join(f"{key}. {text}" for key, text in zip("ABCD", example.choices, strict=True))
    return f"{example.question}\n\n{choices}\n\nRespond with exactly one uppercase letter (A, B, C, or D)."


def request(example):
    return {"model": MODEL, "temperature": 0, "max_completion_tokens": 4,
            "messages": [{"role": "user", "content": prompt(example)}]}


def score(reply, gold):
    return int(reply in (gold, gold + "\n", gold + "\r\n"))


def panel(source):
    _, examples = read_source(source)
    if dataset_digest(examples) != PINNED_TEST_DIGEST:
        raise ValueError("Expected the pinned MMLU test split")
    names = PANEL.read_text().splitlines()
    index = {item.name: item for item in examples}
    if len(names) != len(set(names)) or len(names) != 570:
        raise ValueError("Expected 570 distinct tasks")
    return [index[name] for name in names]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export", type=Path, help="New directory for request JSON files")
    mode.add_argument("--responses", type=Path, help="One round of task ID to raw completion JSON")
    args = parser.parse_args()
    examples = panel(args.source)
    if args.export:
        args.export.mkdir(parents=True, exist_ok=False)
        for item in examples:
            (args.export / f"{item.name}.json").write_bytes(json.dumps(request(item), sort_keys=True).encode())
        return
    replies = json.loads(args.responses.read_bytes())
    if set(replies) != {item.name for item in examples} or not all(isinstance(x, str) for x in replies.values()):
        raise ValueError("Supply exactly one string per panel task, including invalid completions")
    correct = sum(score(replies[item.name], item.gold) for item in examples)
    print(f"{correct}/{len(examples)} ({100 * correct / len(examples):.2f}%)")


if __name__ == "__main__":
    main()
