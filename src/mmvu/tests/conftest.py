"""A small synthetic MMVU checkout. No upstream question or video is copied."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

from mmvu import adapter, catalog

CONSTANT = """
from string import Template

MAX_TOKENS = 1024
MC_COT = Template("Q: $question\\n$optionized_str\\nEnd with $$LETTER.")
OPEN_COT = Template("Q: $question\\nEnd with $$ANSWER.")
MC_DO = Template("Q: $question\\n$optionized_str\\nLetter only.")
OPEN_DO = Template("Q: $question\\nShort answer only.")
COT_PROMPT = {"multiple-choice": MC_COT, "open-ended": OPEN_COT}
DO_PROMPT = {"multiple-choice": MC_DO, "open-ended": OPEN_DO}
"""

EVAL_UTILS = """
from openai import AsyncAzureOpenAI
from pydantic import BaseModel
from utils.api_utils import not_available_here


class EvaluationOutput(BaseModel):
    extracted_answer: str
    correct: bool


INSTRUCTION = "Judge. "
MULTI_CHOICE_INSTRUCTION = INSTRUCTION + "Letter."
OPEN_ENDED_INSTRUCTION = INSTRUCTION + "Concept."


def prepare_evaluation_message(example, response):
    kind = example["question_type"]
    system = OPEN_ENDED_INSTRUCTION if kind == "open-ended" else MULTI_CHOICE_INSTRUCTION
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": f"{example['answer']}|{response}"},
    ]


async def get_acc_async(examples, client):
    raise AssertionError
"""


def write_video(path: Path, frames: int, size: tuple[int, int] = (64, 48)) -> Path:
    """Write a video whose frames all differ."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fourcc = cv2.VideoWriter.fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, 10.0, size)
    assert writer.isOpened()
    for index in range(frames):
        frame = np.full((size[1], size[0], 3), (index * 7) % 256, dtype=np.uint8)
        cv2.putText(frame, str(index), (2, 30), 0, 0.9, (0, 0, 255), 2)
        writer.write(frame)
    writer.release()
    return path


def commit_all(root: Path) -> str:
    environment = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
    }

    def git(*arguments: str) -> str:
        return subprocess.run(
            ["git", "-C", str(root), *arguments],
            check=True,
            capture_output=True,
            text=True,
            env=environment,
        ).stdout.strip()

    if not (root / ".git").exists():
        git("init", "--quiet")
    git("add", "--all")
    identity = ("-c", "user.name=test", "-c", "user.email=test@example.invalid")
    git(*identity, "commit", "--quiet", "--message", "synthetic")
    return git("rev-parse", "HEAD")


def row(number: int, kind: str, video: str, answer: str) -> dict:
    options = ["one", "two", "three", "four", "five"]
    if kind == "open-ended":
        options = [""] * 5
    return {
        "id": f"validation_{number}",
        "video": catalog.VIDEO_URL_PREFIX + video,
        "youtube_url": "https://video.example.invalid/SOURCE_URL_MARKER",
        "question_type": kind,
        "metadata": {
            "subject": "Testing",
            "textbook": "TEXTBOOK_MARKER",
            "knowledge": ["https://knowledge.example.invalid/KNOWLEDGE_MARKER"],
            "rationale": "RATIONALE_MARKER",
        },
        "question": f"Synthetic question {number}? It costs $5 {{prompt}}",
        "choices": dict(zip("ABCDE", options, strict=True)),
        "answer": answer,
    }


@pytest.fixture
def video_dir(tmp_path: Path) -> Path:
    root = tmp_path / "videos-cache"
    write_video(root / "videos/Test/0.mp4", 40)
    write_video(root / "videos/Test/1.mp4", 5)
    return root


@pytest.fixture
def checkout(tmp_path: Path, video_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "upstream"
    rows = [
        row(0, "open-ended", "videos/Test/0.mp4", "ANSWER_MARKER"),
        row(1, "multiple-choice", "videos/Test/0.mp4", "C"),
        row(2, "multiple-choice", "videos/Test/1.mp4", "A"),
    ]
    files = {
        "data/validation.json": json.dumps(rows),
        "utils/constant.py": CONSTANT,
        "utils/eval_utils.py": EVAL_UTILS,
    }
    for name, content in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(content, encoding="utf-8")
    commit = commit_all(root)
    index = {
        "revision": catalog.DATASET_REVISION,
        "videos": {
            path.relative_to(video_dir).as_posix(): {
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "size": path.stat().st_size,
            }
            for path in sorted(video_dir.rglob("*.mp4"))
        },
    }
    index_path = tmp_path / "video_index.json"
    index_path.write_text(json.dumps(index), encoding="utf-8")
    monkeypatch.setattr(catalog, "UPSTREAM_COMMIT", commit)
    monkeypatch.setattr(adapter, "UPSTREAM_COMMIT", commit)
    monkeypatch.setattr(catalog, "VIDEO_INDEX", index_path)
    monkeypatch.setattr(
        catalog, "EXPECTED_COUNTS", {"multiple-choice": 2, "open-ended": 1}
    )
    return root
