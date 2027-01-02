"""Read-only access to a pinned MMVU checkout.

The MMVU repository has no license file, so this adapter ships neither its
questions nor its prompts. Both are read from the checkout at generation time.
"""

from __future__ import annotations

import ast
import json
import subprocess
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from string import Template
from typing import Any

UPSTREAM_REPOSITORY = "https://github.com/yale-nlp/MMVU"
UPSTREAM_COMMIT = "4d54223d912f498707c105ab645a921abce6e39a"
DATASET_REPOSITORY = "https://huggingface.co/datasets/yale-nlp/MMVU"
DATASET_REVISION = "b937f414a87e9012acba49d95669020b24fa9ee9"
VIDEO_URL_PREFIX = f"{DATASET_REPOSITORY}/resolve/main/"
VIDEO_INDEX = Path(__file__).parent / "data" / "video_index.json"

QUESTION_TYPES = ("multiple-choice", "open-ended")
EXPECTED_COUNTS = {"multiple-choice": 625, "open-ended": 375}
PROMPTS = {"cot": "COT_PROMPT", "direct-output": "DO_PROMPT"}
JUDGE_NAMES = (
    "EvaluationOutput",
    "INSTRUCTION",
    "MULTI_CHOICE_INSTRUCTION",
    "OPEN_ENDED_INSTRUCTION",
    "prepare_evaluation_message",
)


class CatalogError(RuntimeError):
    """The upstream source is not what this adapter was written for."""


@dataclass(frozen=True)
class Video:
    path: str
    sha256: str
    size: int

    @property
    def url(self) -> str:
        """The upstream URL, pinned to a revision instead of ``main``."""
        return f"{DATASET_REPOSITORY}/resolve/{DATASET_REVISION}/{self.path}"


@dataclass(frozen=True)
class Question:
    source_id: str
    question_type: str
    question: str
    choices: dict[str, str]
    answer: str
    subject: str
    video: Video

    @property
    def harbor_id(self) -> str:
        return self.source_id.replace("_", "-")

    @property
    def judge_record(self) -> dict[str, Any]:
        """The fields the upstream judge prompt reads, and nothing else."""
        return {
            "id": self.source_id,
            "question_type": self.question_type,
            "question": self.question,
            "choices": self.choices,
            "answer": self.answer,
        }


def _select_definitions(source: str, names: tuple[str, ...], origin: str) -> str:
    """Copy named top-level definitions verbatim, in source order."""
    found: dict[str, str] = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
        elif isinstance(node, ast.FunctionDef | ast.ClassDef):
            name = node.name
        else:
            continue
        if name in names:
            found[name] = ast.get_source_segment(source, node) or ""
    missing = sorted(set(names) - set(found))
    if missing:
        raise CatalogError(f"{origin} no longer defines {missing}")
    return "\n\n\n".join(found.values()) + "\n"


class Catalog:
    def __init__(self, root: Path) -> None:
        self.root = root

    @cached_property
    def questions(self) -> list[Question]:
        index = json.loads(VIDEO_INDEX.read_text(encoding="utf-8"))
        if index["revision"] != DATASET_REVISION:
            raise CatalogError("video_index.json belongs to another dataset revision")
        videos = {
            path: Video(path, entry["sha256"], entry["size"])
            for path, entry in index["videos"].items()
        }
        path = self.root / "data/validation.json"
        questions = []
        for row in json.loads(path.read_text(encoding="utf-8")):
            url = row["video"]
            video = videos.get(url.removeprefix(VIDEO_URL_PREFIX))
            if not url.startswith(VIDEO_URL_PREFIX) or video is None:
                raise CatalogError(f"{row['id']}: unknown video {url!r}")
            if row["question_type"] not in QUESTION_TYPES:
                raise CatalogError(f"{row['id']}: unknown type {row['question_type']}")
            questions.append(
                Question(
                    source_id=row["id"],
                    question_type=row["question_type"],
                    question=row["question"],
                    choices=row["choices"],
                    answer=row["answer"],
                    subject=row["metadata"]["subject"],
                    video=video,
                )
            )
        counts = {
            kind: sum(question.question_type == kind for question in questions)
            for kind in QUESTION_TYPES
        }
        if counts != EXPECTED_COUNTS:
            raise CatalogError(f"expected {EXPECTED_COUNTS} questions, found {counts}")
        if len({question.source_id for question in questions}) != len(questions):
            raise CatalogError("question IDs are not unique")
        return questions

    @cached_property
    def judge_source(self) -> str:
        """The upstream judge prompt code, extracted without its API client."""
        source = (self.root / "utils/eval_utils.py").read_text(encoding="utf-8")
        body = _select_definitions(source, JUDGE_NAMES, "utils/eval_utils.py")
        return (
            f"# Extracted verbatim from {UPSTREAM_REPOSITORY}\n"
            f"# utils/eval_utils.py at {UPSTREAM_COMMIT}.\n"
            "from pydantic import BaseModel\n\n\n" + body
        )

    @cached_property
    def _prompts(self) -> dict[str, dict[str, Template]]:
        """Read the prompt constants without executing upstream code."""
        source = (self.root / "utils/constant.py").read_text(encoding="utf-8")
        templates: dict[str, Template] = {}
        groups: dict[str, dict[str, Template]] = {}
        for node in ast.parse(source).body:
            if not isinstance(node, ast.Assign):
                continue
            target, value = node.targets[0], node.value
            if not isinstance(target, ast.Name):
                continue
            if isinstance(value, ast.Call) and ast.unparse(value.func) == "Template":
                templates[target.id] = Template(ast.literal_eval(value.args[0]))
            elif isinstance(value, ast.Dict):
                groups[target.id] = {
                    ast.literal_eval(key): templates[item.id]
                    for key, item in zip(value.keys, value.values, strict=True)
                    if key is not None and isinstance(item, ast.Name)
                }
        prompts = {name: groups.get(constant, {}) for name, constant in PROMPTS.items()}
        if any(set(group) != set(QUESTION_TYPES) for group in prompts.values()):
            raise CatalogError("utils/constant.py no longer has the expected prompts")
        return prompts

    def render_prompt(self, question: Question, prompt: str) -> str:
        """Mirror ``prepare_qa_text_input``."""
        template = self._prompts[prompt][question.question_type]
        if question.question_type == "multiple-choice":
            options = "\n".join(f"{k}: {v}" for k, v in question.choices.items())
            return template.substitute(
                question=question.question, optionized_str=options
            )
        return template.substitute(question=question.question)


def _git(root: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), *arguments],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise CatalogError(f"git {arguments[0]} failed: {completed.stderr.strip()}")
    return completed.stdout.strip()


def clone_upstream(target: Path) -> Path:
    target.mkdir(parents=True)
    _git(target, "init", "--quiet")
    _git(target, "fetch", "--quiet", "--depth=1", UPSTREAM_REPOSITORY, UPSTREAM_COMMIT)
    _git(target, "checkout", "--quiet", "--detach", "FETCH_HEAD")
    return target


def open_catalog(root: Path) -> Catalog:
    """Open a checkout only if it is the pinned commit without local changes."""
    commit = _git(root, "rev-parse", "HEAD")
    if commit != UPSTREAM_COMMIT:
        raise CatalogError(f"expected MMVU {UPSTREAM_COMMIT}, found {commit}")
    if _git(root, "status", "--porcelain"):
        raise CatalogError(f"{root} has local changes")
    return Catalog(root)
