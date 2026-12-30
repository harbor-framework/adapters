"""Reconstruct paired request bytes and verify the published measurements offline."""

import argparse
import hashlib
import itertools
import json
import re
import statistics
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXPERIMENT, = json.loads((ROOT / "parity_experiment.json").read_bytes())
SIDES = ("original", "harbor")
VALID_REPLIES = {letter + ending: letter for letter in "ABCD" for ending in ("", "\n", "\r\n")}
VALID_HASHES = {hashlib.sha256(reply.encode()).hexdigest(): letter for reply, letter in VALID_REPLIES.items()}


def request(text):
    marker = "\n\nWrite exactly one uppercase letter (A, B, C, or D) to "
    suffix = "\n\nRespond with exactly one uppercase letter (A, B, C, or D)."
    question, found, _ = text.rpartition(marker)
    if not found:
        raise ValueError("Unexpected task instruction")
    body = {"model": EXPERIMENT["model"], "temperature": 0, "max_completion_tokens": 4,
            "messages": [{"role": "user", "content": question + suffix}]}
    return json.dumps(body, sort_keys=True).encode()


def check_native(row):
    trial = row["native"]
    result = trial["result"]
    assert result["exception_info"] is None
    assert result["verifier_environment_mode"] == "separate"
    assert result["task_name"].split("/")[-1] == row["task"]
    assert trial["lock"]["task"]["digest"] == row["request"]["task_digest"]
    assert trial["reward"] == row["reward"] == result["verifier_result"]["rewards"]["reward"]
    proof = trial["proof"]
    assert trial["answer"] == row["response"]["completion"], "Replay differs from the recorded reply"
    data = trial["answer"].encode()
    assert proof["bytes_read"] == len(data)
    assert proof["sha256"] == hashlib.sha256(data).hexdigest()


def check_private_reward(row, gold):
    if row["response"]["side"] == "harbor":
        check_native(row)
        reply = row["native"]["answer"]
    else:
        reply = row["response"]["completion"]
    assert isinstance(reply, str) and gold in tuple("ABCD")
    expected = int(VALID_REPLIES.get(reply) == gold)
    assert row["reward"] == expected, f"Reward mismatch for {row['task']}"
    return expected


def load_scores(folder, archive):
    answers = panel_answers(archive)
    scores, digests = {}, {}
    responses = set()
    for i in ROUNDS:
        for side in SIDES:
            path = folder / f"{side}_parity" / f"trial{i}.jsonl"
            for line in path.read_bytes().splitlines():
                row = json.loads(line)
                key = (i, row["task"], side)
                response = row["response"]
                assert response["task"] == row["task"] and response["side"] == side
                assert response["model"] == EXPERIMENT["model"]
                assert response["id_sha256"] not in responses
                responses.add(response["id_sha256"])
                payload = json.dumps(row["request"]["payload"], sort_keys=True).encode()
                digest = hashlib.sha256(payload).hexdigest()
                assert response["request_sha256"] == row["request"]["request_sha256"] == digest
                assert key not in scores and row["reward"] in (0, 1)
                assert row["events"][-1]["state"] == "done"
                name = row["task"]
                task_digest = row["request"]["task_digest"]
                assert digests.setdefault(name, task_digest) == task_digest
                reward = check_private_reward(row, answers[name])
                scores[key] = (reward, digest)
    assert fingerprint(digests) == PAIRED_DIGESTS, "Unexpected paired task digests"
    assert len(scores) == len(ROUNDS) * 2 * EXPERIMENT["parity_benchmark_size"]
    return scores


# Independent pins for the recorded replay version and the rebuilt panel.
PAIRED_DIGESTS = "759cd85e510064b82c972f405357a85a4f810f64604c292da2b236316923f1e8"
PANEL_FILES = "4ca8f03be947e07fe00bef24c841b4b1c3851e3eb4aaa1d9726381e46f20158b"


def fingerprint(mapping):
    return hashlib.sha256(json.dumps(mapping, sort_keys=True).encode()).hexdigest()


def panel_answers(archive):
    answers, files = {}, {}
    with tarfile.open(archive) as tasks:
        for member in tasks:
            path = Path(member.name)
            if member.isdir() or path.name.startswith("._") or path.as_posix() in ("manifest.json", "dataset.toml"):
                continue
            assert member.isfile() and str(path) not in files
            data = tasks.extractfile(member).read()
            files[str(path)] = hashlib.sha256(data).hexdigest()
            if str(path).endswith("/tests/gold.txt"):
                answers[path.parts[0]] = data.decode().rstrip("\n")
    assert fingerprint(files) == PANEL_FILES, "Unexpected panel files or task content"
    assert len(answers) == EXPERIMENT["parity_benchmark_size"]
    return answers


def check_prediction(row, gold):
    value = row["prediction"]
    completion = row["completion_sha256"]
    assert re.fullmatch("[0-9a-f]{64}", completion)
    assert VALID_HASHES.get(completion) == value
    assert row["reward"] == int(value == gold)
    if row["side"] == "harbor":
        assert row["answer_sha256"] == completion
        assert row["verifier_reward"] == row["reward"]


def public_scores(folder, archive):
    answers = panel_answers(archive)
    scores, digests = {}, {}
    for i, side in itertools.product(ROUNDS, SIDES):
        path = folder / f"{side}_parity" / f"trial{i}.jsonl"
        for line in path.read_bytes().splitlines():
            row = json.loads(line)
            name = row["task"]
            key = (i, name, side)
            assert row["side"] == side and row["round"] == i and key not in scores
            assert re.fullmatch("sha256:[0-9a-f]{64}", row["task_digest"])
            assert digests.setdefault(name, row["task_digest"]) == row["task_digest"]
            check_prediction(row, answers[name])
            scores[key] = (row["reward"], row["request_sha256"])
    assert fingerprint(digests) == PAIRED_DIGESTS, "Unexpected paired task digests"
    assert len(scores) == len(ROUNDS) * len(SIDES) * len(answers)
    return scores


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
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    if (args.evidence / "builds/paired.json").is_file():
        scores = load_scores(args.evidence, args.archive)
    else:
        scores = public_scores(args.evidence, args.archive)
    verify_requests(args.archive, scores, args.export)
    verify_statistics(scores)
