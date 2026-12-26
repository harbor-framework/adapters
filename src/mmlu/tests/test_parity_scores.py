"""Check private replay evidence and public hashes against the same scoring contract."""

import hashlib
from pathlib import Path
from runpy import run_path

import pytest

from mmlu.original import score

ROOT = Path(__file__).resolve().parents[1]
parity = run_path(ROOT / "verify_parity.py")
grade = run_path(ROOT / "src/mmlu/task-template/tests/grade.py")["score"]


def private_row(reply, reward, side="harbor"):
    data = reply.encode()
    return {
        "task": "example",
        "request": {"task_digest": "digest"},
        "response": {"completion": reply, "side": side},
        "reward": reward,
        "native": {
            "answer": reply,
            "reward": reward,
            "lock": {"task": {"digest": "digest"}},
            "proof": {"bytes_read": len(data), "sha256": hashlib.sha256(data).hexdigest()},
            "result": {
                "exception_info": None,
                "task_name": "mmlu/example",
                "verifier_environment_mode": "separate",
                "verifier_result": {"rewards": {"reward": reward}},
            },
        },
    }


@pytest.mark.parametrize("side", ["original", "harbor"])
def test_per_task_reward_swap_is_rejected(side):
    # Both records agree with their own metadata and still sum to one.
    for row in (private_row("B", 0, side), private_row("A", 1, side)):
        with pytest.raises(AssertionError, match="Reward mismatch"):
            parity["check_private_reward"](row, "B")


def test_replay_must_preserve_bytes():
    row = private_row("B", 1)
    row["response"]["completion"] = "B\n"
    with pytest.raises(AssertionError, match="Replay differs"):
        parity["check_private_reward"](row, "B")


@pytest.mark.parametrize("ending", ["", "\n", "\r\n"])
def test_accepted_encodings(ending):
    for letter in "ABCD":
        reply = letter + ending
        digest = hashlib.sha256(reply.encode()).hexdigest()
        for side in ("original", "harbor"):
            row = dict(side=side, completion_sha256=digest, answer_sha256=digest,
                       prediction=letter, reward=1, verifier_reward=1)
            parity["check_prediction"](row, letter)
            assert parity["check_private_reward"](private_row(reply, 1, side), letter) == 1
            assert grade(reply.encode(), letter.encode()) == score(reply, letter) == 1
            row.update(prediction=None, reward=0, verifier_reward=0)
            with pytest.raises(AssertionError):
                parity["check_prediction"](row, letter)


def test_malformed_and_incorrect_replies():
    for reply in ("", "B ", " B", "B\r", "B\n\n", "B\t", "BB", "A"):
        assert grade(reply.encode(), b"B") == score(reply, "B") == 0
        assert parity["check_private_reward"](private_row(reply, 0), "B") == 0
