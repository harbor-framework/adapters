"""Rebuild the single-turn requests and check the public, normalized score tables offline."""

import argparse
import csv
import hashlib
import json
import tarfile
from collections import Counter
from pathlib import Path

from verify_parity import panel_answers, request


def payload(instruction, side):
    messages = [{"role": "user", "content": instruction}]
    if side == "original":
        messages = json.loads(request(instruction))["messages"]
    body = dict(model="gpt-5.6-luna", temperature=0, max_completion_tokens=1024,
                reasoning_effort="low", messages=messages)
    if side == "tool":
        function = {
            "name": "write_answer",
            "description": "Write the answer to /app/output/answer.txt",
            "parameters": {
                "type": "object",
                "properties": {"answer": {"type": "string", "enum": list("ABCD")}},
                "required": ["answer"],
                "additionalProperties": False,
            },
        }
        body["tools"] = [{"type": "function", "function": function}]
        body["tool_choice"] = {"type": "function", "function": {"name": "write_answer"}}
    return json.dumps(body, sort_keys=True).encode()


def rows(path):
    with path.open(newline="") as stream:
        result = list(csv.DictReader(stream))
    indexed = {r["task_id"]: r for r in result}
    assert len(indexed) == len(result)
    return indexed


def check(row, gold, prefix=""):
    answer = row[prefix + "answer"]
    assert answer in ("", "A", "B", "C", "D")
    assert row[prefix + "reward"] == str(int(answer == gold))
    return int(answer == gold)


def verify(archive, folder, export):
    gold = panel_answers(archive)
    single = rows(folder / "single-turn.csv")
    cli = rows(folder / "cli.csv")
    retry = rows(folder / "anomalies.csv")
    assert single.keys() == cli.keys() == gold.keys()
    assert retry.keys() == {k for k, r in single.items() if r["tool_status"] != "valid_tool"}
    totals, failures, direct = Counter(), Counter(), Counter()
    if export:
        export.mkdir(parents=True, exist_ok=False)
    with tarfile.open(archive) as tasks:
        for member in tasks:
            if not member.name.endswith("/instruction.md"):
                continue
            name = Path(member.name).parent.name
            instruction = tasks.extractfile(member).read().decode()
            row = single[name]
            assert row["round"] == cli[name]["round"] == "1"
            assert cli[name]["round1_original_reward"] == row["original_reward"]
            for side in ("original", "direct", "tool"):
                body = payload(instruction, side)
                assert hashlib.sha256(body).hexdigest() == row[side + "_request_sha256"]
                if export:
                    (export / f"{name}.{side}.json").write_bytes(body)
                totals[side] += check(row, gold[name], side + "_")
            assert row["original_status"] == "choice" and row["original_answer"]
            assert (row["direct_status"] == "choice") == bool(row["direct_answer"])
            direct[row["direct_status"]] += 1
            assert (row["tool_status"] == "valid_tool") == bool(row["tool_answer"])
            assert cli[name]["file_status"] == ("read" if cli[name]["answer"] else "missing_or_nonregular")
            totals["cli"] += check(cli[name], gold[name])
            if name in retry:
                r = retry[name]
                assert r["initial_type"] == row["tool_status"]
                assert r["initial_reward"] == row["tool_reward"] == "0"
                assert r["request_sha256"] == row["tool_request_sha256"]
                assert r["valid"] == str(int(bool(r["answer"])))
                failures[r["initial_type"]] += 1
                totals["valid"] += int(r["valid"])
                totals["correct"] += check(r, gold[name])
    assert direct == dict(choice=451, empty=117, whitespace=1, other=1)
    assert failures == dict(ascii_art_without_tool=33, letter_without_tool=15)
    assert totals == dict(original=520, direct=419, tool=443, cli=513, valid=48, correct=38)
    for side in ("original", "direct", "tool", "cli"):
        print(side, f"{totals[side]}/{len(gold)}")
    print("Recovered valid", totals["valid"], "correct", totals["correct"], "of", len(retry))
    print("Diagnostic only", totals["tool"] + totals["correct"], "of", len(gold))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without optimization to enable verification")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    verify(args.archive, args.evidence, args.export)
