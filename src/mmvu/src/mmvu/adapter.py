"""Convert MMVU validation questions to Harbor tasks."""

from __future__ import annotations

import hashlib
import json
import logging
import random
import re
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from mmvu.catalog import (
    DATASET_REVISION,
    PROMPTS,
    UPSTREAM_COMMIT,
    Catalog,
    Question,
    open_catalog,
)
from mmvu.runtime.fetch_video import fetch
from mmvu.storage import Dataset

logger = logging.getLogger(__name__)

PACKAGE = Path(__file__).parent
TEMPLATE = PACKAGE / "task-template"
RUNTIME = PACKAGE / "runtime"
AUTHORS = (
    "Yilun Zhao",
    "Lujing Xie",
    "Haowei Zhang",
    "Guo Gan",
    "Yitao Long",
    "Zhiyuan Hu",
    "Tongyan Hu",
    "Weiyuan Chen",
    "Chuhan Li",
    "Junyang Song",
    "Zhijian Xu",
    "Chengye Wang",
    "Weifeng Pan",
    "Ziyao Shangguan",
    "Xiangru Tang",
    "Zhenwen Liang",
    "Yixin Liu",
    "Chen Zhao",
    "Arman Cohan",
)
DEFAULT_ALLOWED_HOSTS = ("api.anthropic.com", "api.openai.com")
DEFAULT_JUDGE_BASE_URL = "https://api.openai.com/v1"
DEFAULT_JUDGE_MODEL = "gpt-5.4-mini-2026-03-17"
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


def parity_sample(questions: list[Question]) -> list[Question]:
    """Allocate 100 slots proportionally by type and subject, largest remainder first."""
    groups: dict[tuple[str, str], list[Question]] = {}
    for q in sorted(questions, key=lambda q: q.source_id):
        groups.setdefault((q.question_type, q.subject), []).append(q)
    total = len(questions)
    if total < 100:
        raise SelectionError("parity requires at least 100 questions")
    sizes = {k: divmod(len(group) * 100, total) for k, group in groups.items()}
    remaining = 100 - sum(n for n, _ in sizes.values())
    extra = sorted(sizes, key=lambda k: (-sizes[k][1], k))[:remaining]
    rng = random.Random(204)
    sample = []
    for k in sorted(groups):
        sample.extend(rng.sample(groups[k], sizes[k][0] + int(k in extra)))
    rng.shuffle(sample)
    return sample


class SelectionError(ValueError):
    """The requested tasks do not exist."""


@dataclass(frozen=True)
class GenerationOptions:
    """Options that change task content and are recorded in the manifest."""

    media: str = "remote"
    frames: int = 32
    prompt: str = "cot"
    judge: str = "openai"
    terminal_as_zero: bool = False
    judge_model: str = DEFAULT_JUDGE_MODEL
    judge_base_url: str = DEFAULT_JUDGE_BASE_URL
    agent_network: str = "allowlist"
    allowed_hosts: tuple[str, ...] = DEFAULT_ALLOWED_HOSTS

    def __post_init__(self) -> None:
        if self.media not in {"remote", "local"}:
            raise ValueError(f"unknown media mode {self.media!r}")
        if self.frames < 1:
            raise ValueError("--frames must be at least 1")
        if self.prompt not in PROMPTS:
            raise ValueError(f"unknown prompt {self.prompt!r}")
        if self.judge not in {"mock", "openai"}:
            raise ValueError(f"unknown judge {self.judge!r}")
        if self.agent_network not in {"allowlist", "public", "no-network"}:
            raise ValueError(f"unknown agent network {self.agent_network!r}")
        if self.agent_network == "allowlist" and not self.allowed_hosts:
            raise ValueError("an allowlist needs at least one host")
        url = urlsplit(self.judge_base_url)
        if url.scheme not in {"http", "https"} or not url.hostname:
            raise ValueError("--judge-base-url must be an http(s) URL")
        if url.username is not None or url.query or url.fragment:
            raise ValueError("--judge-base-url must not contain credentials")

    @property
    def judge_host(self) -> str:
        return str(urlsplit(self.judge_base_url).hostname)


def fill(template: str, values: dict[str, str]) -> str:
    """Fill ``{name}`` once; inserted text is never expanded again."""
    return _PLACEHOLDER.sub(lambda match: values[match.group(1)], template)


def toml_value(value: object) -> str:
    """JSON strings and arrays of strings are valid TOML."""
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def network(mode: str, hosts: tuple[str, ...]) -> str:
    lines = [f'network_mode = "{mode}"']
    if mode == "allowlist":
        lines.append(f"allowed_hosts = {toml_value(list(hosts))}")
    return "\n".join(lines)


class MMVUAdapter:
    """Generate one Harbor task per public validation question."""

    def __init__(
        self,
        output_dir: Path,
        source_dir: Path,
        *,
        limit: int | None = None,
        split: str = "all",
        task_ids: list[str] | None = None,
        overwrite: bool = False,
        question_type: str = "all",
        video_dir: Path | None = None,
        options: GenerationOptions | None = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.source_dir = Path(source_dir)
        self.limit = limit
        self.split = split
        self.task_ids = task_ids
        self.overwrite = overwrite
        self.question_type = question_type
        self.video_dir = Path(video_dir) if video_dir else None
        self.options = options or GenerationOptions()
        if self.options.media == "local" and self.video_dir is None:
            raise ValueError("local media needs a video directory")

    def select(self, questions: list[Question]) -> list[Question]:
        if self.limit is not None and self.limit < 1:
            raise SelectionError("--limit must be at least 1")
        if self.split == "parity":
            questions = parity_sample(questions)
        if self.question_type != "all":
            questions = [q for q in questions if q.question_type == self.question_type]
        if self.task_ids:
            known = {name: q for q in questions for name in (q.harbor_id, q.source_id)}
            unknown = [name for name in self.task_ids if name not in known]
            if unknown:
                raise SelectionError(f"unknown task IDs: {', '.join(unknown)}")
            questions = list(
                {known[name].harbor_id: known[name] for name in self.task_ids}.values()
            )
        return questions[: self.limit]

    def run(self) -> list[Path]:
        """Write the selected tasks and return the ones that were written."""
        catalog = open_catalog(self.source_dir)
        selected = self.select(catalog.questions)
        identity = {
            "adapter": "mmvu",
            "verifier_sha256": hashlib.sha256(
                (RUNTIME / "mmvu_verify.py").read_bytes()
            ).hexdigest(),
            "source_commit": UPSTREAM_COMMIT,
            "dataset_revision": DATASET_REVISION,
            "options": json.loads(json.dumps(asdict(self.options))),
        }
        dataset = Dataset(self.output_dir, identity)
        with dataset.locked():
            return self._write_tasks(dataset, catalog, selected)

    def _write_tasks(
        self, dataset: Dataset, catalog: Catalog, selected: list[Question]
    ) -> list[Path]:
        dataset.open({q.harbor_id for q in selected}, overwrite=self.overwrite)
        written = []
        for position, question in enumerate(selected, 1):
            name = question.harbor_id
            if not self.overwrite and dataset.is_complete(name):
                continue
            dataset.replace(
                name,
                lambda output, q=question: self.build_task(catalog, q, output),
                {
                    "source_question_id": question.source_id,
                    "question_type": question.question_type,
                    "video": question.video.path,
                    "video_sha256": question.video.sha256,
                },
            )
            written.append(self.output_dir / name)
            logger.debug("[%d/%d] %s", position, len(selected), name)
        # An overwrite can change the identity without changing a task.
        dataset.save()
        return written

    # ------------------------------------------------------------------
    # One task
    # ------------------------------------------------------------------

    def build_task(self, catalog: Catalog, question: Question, output: Path) -> None:
        shutil.copytree(TEMPLATE, output, dirs_exist_ok=True)
        self._render(output / "task.toml", self._task_values(question))
        self._render(
            output / "instruction.md",
            {
                "media_intro": self._media_intro(),
                "prompt": catalog.render_prompt(question, self.options.prompt).rstrip(
                    "\n"
                ),
            },
        )
        self._write_environment(question, output / "environment")
        self._write_tests(catalog, question, output / "tests")
        (output / "solution/response.txt").write_text(
            f"Therefore, the final answer is: {question.answer}\n", encoding="utf-8"
        )

    @staticmethod
    def _render(path: Path, values: dict[str, str]) -> None:
        text = path.read_text(encoding="utf-8")
        path.write_text(fill(text, values), encoding="utf-8")

    def _media_intro(self) -> str:
        """Say only what the order of images in the upstream request implies."""
        count = self.options.frames
        if count == 1:
            return "The image `/workspace/frames/frame_0.jpg` is a frame from a video."
        width = len(str(count - 1))
        first, last = f"{0:0{width}d}", str(count - 1)
        return (
            f"The {count} images in `/workspace/frames/` are frames from one video in "
            f"temporal order, from `frame_{first}.jpg` to `frame_{last}.jpg`. "
            "View all of them before you answer."
        )

    def _task_values(self, question: Question) -> dict[str, str]:
        options = self.options
        if options.judge == "openai":
            verifier_env = {
                "MMVU_JUDGE_MODE": "openai",
                "MMVU_TERMINAL_AS_ZERO": str(int(options.terminal_as_zero)),
                "MMVU_PROMPT": options.prompt,
                "MMVU_FRAMES": str(options.frames),
                "MMVU_JUDGE_MODEL": options.judge_model,
                "MMVU_JUDGE_BASE_URL": options.judge_base_url,
                "MMVU_JUDGE_API_KEY": "${MMVU_JUDGE_API_KEY}",
            }
            verifier_network = network("allowlist", (options.judge_host,))
        else:
            verifier_env = {"MMVU_JUDGE_MODE": "mock"}
            verifier_network = network("no-network", ())
        kind = question.question_type
        return {
            "harbor_task_id": question.harbor_id,
            "source_id": question.source_id,
            "description": toml_value(f"MMVU {kind} question on {question.subject}"),
            "authors": "\n".join(
                f"    {{ name = {toml_value(name)} }}," for name in AUTHORS
            ),
            "keywords": toml_value(["mmvu", "video", "multimodal", kind]),
            "source_commit": UPSTREAM_COMMIT,
            "dataset_revision": DATASET_REVISION,
            "question_type": kind,
            "subject": toml_value(question.subject),
            "prompt": options.prompt,
            "frames": str(options.frames),
            "judge": options.judge_model if options.judge == "openai" else "mock",
            "agent_network": network(options.agent_network, options.allowed_hosts),
            "verifier_env": "\n".join(
                f"{key} = {toml_value(value)}" for key, value in verifier_env.items()
            ),
            "verifier_network": verifier_network,
        }

    def _write_environment(self, question: Question, environment: Path) -> None:
        video = question.video
        local = self.options.media == "local"
        if local:
            assert self.video_dir is not None
            cached = self.video_dir / video.path
            fetch(video.url, video.sha256, video.size, cached)
            shutil.copyfile(cached, environment / "video.mp4")
        self._render(
            environment / "Dockerfile",
            {
                "frames": str(self.options.frames),
                "video_file": "video.mp4 " if local else "",
            },
        )
        for name in ("fetch_video.py", "extract_frames.py"):
            shutil.copyfile(RUNTIME / name, environment / name)
        spec = {"url": video.url, "sha256": video.sha256, "size": video.size}
        self._write_json(environment / "video.json", spec)

    def _write_tests(self, catalog: Catalog, question: Question, tests: Path) -> None:
        shutil.copyfile(RUNTIME / "mmvu_verify.py", tests / "mmvu_verify.py")
        (tests / "upstream_judge.py").write_text(catalog.judge_source, encoding="utf-8")
        self._write_json(tests / "question.json", question.judge_record)

    @staticmethod
    def _write_json(path: Path, value: Any) -> None:
        text = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
        path.write_text(text, encoding="utf-8")
