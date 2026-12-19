"""Reconstruct paired request bytes and verify the published measurements offline."""

import argparse
import csv
import hashlib
import json
import statistics
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXPERIMENT, = json.loads((ROOT / "parity_experiment.json").read_bytes())
GSM = EXPERIMENT["adapter_name"] == "gsm8k"
SIDES = ("original", "harbor")


def request(text):
    if GSM:
        marker = "\n\nWrite the final number on its own in "
        suffix = "\n\nSolve the problem. End with a line in the format #### NUMBER."
    else:
        marker = "\n\nWrite exactly one uppercase letter (A, B, C, or D) to "
        suffix = "\n\nRespond with exactly one uppercase letter (A, B, C, or D)."
    question, found, _ = text.rpartition(marker)
    if not found:
        raise ValueError("Unexpected task instruction")
    body = {"model": EXPERIMENT["model"], "temperature": 0, "max_completion_tokens": 768 if GSM else 4,
            "messages": [{"role": "user", "content": question + suffix}]}
    return json.dumps(body, sort_keys=True).encode()


def rows(name):
    with (ROOT / "evidence" / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def load_scores():
    if GSM:
        data = rows("scores.csv")
        assert len(data) == len({r["task"] for r in data}) == 1319
        return {(1, r["task"], s): (int(r[s]), r["request_sha256"]) for r in data for s in SIDES}
    data = rows("inference.csv")
    trials = rows("native.csv")
    result = {(int(r["round"]), r["task"], r["side"]): (int(r["reward"]), r["request_sha256"]) for r in data}
    assert len(result) == len(data) == 3420
    assert len(trials) == len({(r["round"], r["task"]) for r in trials}) == 1710
    for row in trials:
        assert result[int(row["round"]), row["task"], "harbor"][0] == int(row["reward"])
    return result


def verify_requests(archive, scores, export):
    expected = {name for _, name, _ in scores}
    seen = set()
    if export:
        export.mkdir(parents=True, exist_ok=False)
    with tarfile.open(archive) as tasks:
        for member in tasks:
            name = Path(member.name).parent.name
            if not member.name.endswith("/instruction.md") or name not in expected:
                continue
            payload = request(tasks.extractfile(member).read().decode())
            digest = hashlib.sha256(payload).hexdigest()
            assert name not in seen and all(scores[i, name, s][1] == digest for i in ROUNDS for s in SIDES)
            seen.add(name)
            if export:
                (export / f"{name}.json").write_bytes(payload)
    assert seen == expected and len(seen) == EXPERIMENT["parity_benchmark_size"]


def verify_statistics(scores):
    metric, = EXPERIMENT["metrics"]
    for side in SIDES:
        totals = [sum(v for (i, _, s), (v, _) in scores.items() if s == side and i == k) for k in ROUNDS]
        rates = [100 * n / EXPERIMENT["parity_benchmark_size"] for n in totals]
        expected = metric[side + "_runs"]
        assert len(rates) == len(expected) and all(abs(x - y) < 1e-12 for x, y in zip(rates, expected))
        result = f"{statistics.mean(rates):.2f}"
        if len(rates) > 1:
            result += f" ± {statistics.stdev(rates) / len(rates) ** 0.5:.2f}"
        assert result == metric[side]
        print(side, totals, result)


ROUNDS = range(1, EXPERIMENT["number_of_runs"] + 1)
if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run Python without optimization to enable verification")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    scores = load_scores()
    verify_requests(args.archive, scores, args.export)
    verify_statistics(scores)
