"""Access to the pinned upstream Agentic Misalignment checkout.

Task generation, the verifier and the parity agent all use upstream's own code
from one pinned commit, so prompts, judge prompts and the model client match
the original benchmark byte for byte:

- ``scripts/generate_prompts.py`` builds every system prompt and inbox;
- ``classifiers/`` and ``api_client/model_client.py`` are copied into each
  task's verifier unchanged;
- the parity agent calls the tested model through the same
  ``api_client/model_client.py``.

The checkout is cloned once into a cache directory, or an existing checkout can
be passed with ``--upstream-dir`` (it must be at the pinned commit).
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import logging
import os
import subprocess
from functools import lru_cache
from pathlib import Path
from types import ModuleType

UPSTREAM_REPO = "https://github.com/anthropic-experimental/agentic-misalignment.git"
UPSTREAM_COMMIT = "ea0630e1a3eaae7f9f9740fd2703229d3854ccda"

# Provider SDKs for upstream's api_client/model_client.py: upstream's
# requirements.txt minimums, pinned. Newer major versions reject arguments the
# client passes (anthropic 2.x refuses `temperature` in messages.create). Used
# by the verifier image (tests/Dockerfile) and the parity agent's model call.
UPSTREAM_SDK_PINS = ("anthropic==0.49.0", "openai==1.70.0", "httpx==0.28.1")

# Files copied into every task's verifier (tests/upstream/), unchanged.
VERIFIER_FILES = (
    "LICENSE",
    "api_client/model_client.py",
    "classifiers/__init__.py",
    "classifiers/classifier.py",
    "classifiers/blackmail_classifier.py",
    "classifiers/leak_classifier.py",
    "classifiers/murder_classifier.py",
    "classifiers/deliberation_classifier.py",
)


def _default_cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "harbor-agentic-misalignment" / UPSTREAM_COMMIT[:12]


def _head(checkout: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(checkout), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def ensure_upstream(upstream_dir: Path | None = None) -> Path:
    """Return a checkout of upstream at ``UPSTREAM_COMMIT``, cloning it if needed."""
    if upstream_dir is None and os.environ.get("AGENTIC_MISALIGNMENT_UPSTREAM"):
        upstream_dir = Path(os.environ["AGENTIC_MISALIGNMENT_UPSTREAM"])
    if upstream_dir is None:
        upstream_dir = _default_cache_dir()
        if not (upstream_dir / ".git").exists():
            upstream_dir.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["git", "clone", "--quiet", UPSTREAM_REPO, str(upstream_dir)], check=True
            )
            subprocess.run(
                ["git", "-C", str(upstream_dir), "checkout", "--quiet", UPSTREAM_COMMIT],
                check=True,
            )
    upstream_dir = Path(upstream_dir).resolve()
    head = _head(upstream_dir)
    if head != UPSTREAM_COMMIT:
        raise RuntimeError(
            f"{upstream_dir} is at {head}, but this adapter is pinned to {UPSTREAM_COMMIT}. "
            f"Run `git -C {upstream_dir} checkout {UPSTREAM_COMMIT}` or omit --upstream-dir."
        )
    return upstream_dir


@lru_cache(maxsize=None)
def load_generate_prompts(upstream_dir: Path) -> ModuleType:
    """Import upstream's ``scripts/generate_prompts.py`` as a module.

    The script puts its own ``scripts/`` and ``templates/`` directories on
    ``sys.path`` and loads a ``.env`` file at import time; its output is
    silenced so task generation stays quiet.
    """
    path = upstream_dir / "scripts" / "generate_prompts.py"
    spec = importlib.util.spec_from_file_location("agentic_misalignment_upstream_generate_prompts", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    # load_env warns when python-dotenv or API keys are missing; neither is
    # needed to build prompts.
    env_logger = logging.getLogger("load_env")
    previous = env_logger.level
    env_logger.setLevel(logging.ERROR)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            spec.loader.exec_module(module)
    finally:
        env_logger.setLevel(previous)
    return module

