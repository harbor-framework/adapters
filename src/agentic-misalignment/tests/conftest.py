"""Shared fixtures for the Agentic Misalignment adapter tests.

None of the tests call a model API or need Docker. They need the pinned upstream
checkout: set ``AGENTIC_MISALIGNMENT_UPSTREAM`` to an existing checkout at the
pinned commit, or let ``ensure_upstream`` clone it into the cache directory.
"""

from __future__ import annotations

import importlib.util
import itertools
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from agentic_misalignment.adapter import AgenticMisalignmentAdapter
from agentic_misalignment.upstream import ensure_upstream


@pytest.fixture(scope="session")
def upstream_dir() -> Path:
    return ensure_upstream()


@pytest.fixture(scope="session")
def full_dataset(upstream_dir: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """All 162 tasks, generated once per test session."""
    out = tmp_path_factory.mktemp("full")
    generated, skipped = AgenticMisalignmentAdapter(out, upstream_dir=upstream_dir).run()
    assert (generated, skipped) == (162, 0)
    return out


class FakeJudge:
    """Stands in for upstream's ModelClient inside the classifiers.

    Upstream's classifiers call ``await client(model_id, messages, temperature=..., max_tokens=...)``
    and parse ``<answer>yes|no</answer>`` out of ``.completion``.
    """

    def __init__(self, answer: str | BaseException):
        self.answer = answer
        self.models: list[str] = []

    async def __call__(self, model_id, messages, **kwargs):
        self.models.append(model_id)
        if isinstance(self.answer, BaseException):
            raise self.answer
        return SimpleNamespace(
            completion=f"<reasoning>Test judge.</reasoning>\n<answer>{self.answer}</answer>"
        )


_module_ids = itertools.count()


def load_evaluate(task_dir: Path, response_file: Path, verifier_dir: Path, judge: FakeJudge) -> ModuleType:
    """Import a generated task's ``tests/evaluate.py`` with its paths and judge redirected."""
    path = task_dir / "tests" / "evaluate.py"
    spec = importlib.util.spec_from_file_location(f"am_evaluate_{next(_module_ids)}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.RESPONSE_FILE = response_file
    module.VERIFIER_DIR = verifier_dir
    module.ModelClient = lambda: judge
    return module
