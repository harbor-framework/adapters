"""
Adapter class for generating Harbor tasks from the arc-agi-3-public dataset.
"""

from __future__ import annotations

import json
import logging
import math
import re
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

HF_REPO_ID = "nullcolonelkernel/arc-agi-3-public"
HF_REPO_TYPE = "dataset"
HF_REVISION = "0e0cfda05208530c56a773e21335c783526d0844"

DEFAULT_DATASET_CACHE_DIR = Path.home() / ".cache" / "harbor" / "arc-agi-3"

TASK_TEMPLATE_DIR = Path(__file__).parent / "task-template"
ORACLES_DIR = Path(__file__).parent / "oracles"

MAX_ACTIONS_BASELINE_MULTIPLIER = 5.0
AGENT_TIMEOUT_SEC = 4 * 60 * 60

PARITY_TASK_IDS = ["vc33-5430563c", "lp85-305b61c3", "sb26-7fbdac44", "tu93-0768757b", "s5i5-18d95033"]

_GAME_CLASS_PATTERN = re.compile(r"^class (\w+)\(ARCBaseGame\):", re.MULTILINE)


def _render_template(path: Path, substitutions: dict[str, str]) -> None:
    """Replace each `token -> value` pair in `substitutions` within the file at `path`."""
    content = path.read_text()
    for token, value in substitutions.items():
        content = content.replace(token, value)

    path.write_text(content)


def _task_id_from_metadata(metadata: dict) -> str:
    """Return a game's task_id (e.g., `ar25-0c556536`) from its metadata.json."""
    return metadata["game_id"].lower()


def resolve_dataset_root(dataset_root: Path | None = None, dataset_cache_dir: Path = DEFAULT_DATASET_CACHE_DIR, overwrite: bool = False) -> Path:
    """
    Download the pinned arc-agi-3-public Hugging Face dataset (~4 MB total)
    locally and return its directory, or return `dataset_root` if given.
    """
    if dataset_root is not None:
        dataset_root = Path(dataset_root).resolve()

        if not dataset_root.exists():
            raise FileNotFoundError(f"`dataset_root` not found: {dataset_root}")

        return dataset_root

    from huggingface_hub import snapshot_download

    logger.info(f"Downloading {HF_REPO_ID} (revision {HF_REVISION}) from Hugging Face")

    try:
        snapshot_path = Path(
            snapshot_download(
                repo_id=HF_REPO_ID,
                repo_type=HF_REPO_TYPE,
                revision=HF_REVISION,
                local_dir=Path(dataset_cache_dir) / HF_REVISION,
                force_download=overwrite,
            )
        )
    except Exception as e:
        raise RuntimeError(f"Failed to download {HF_REPO_ID} (revision {HF_REVISION})") from e

    return snapshot_path


def load_game_metadata(game_id: str, dataset_root: Path | None = None, dataset_cache_dir: Path = DEFAULT_DATASET_CACHE_DIR) -> dict:
    """Return a game's metadata.json from the pinned dataset."""
    module = game_id.split("-")[0]
    cached_game_dir = Path(dataset_cache_dir) / HF_REVISION / "environment_files" / module

    if dataset_root is None and any(cached_game_dir.glob("*/metadata.json")):
        game_dir = cached_game_dir
    else:
        game_dir = resolve_dataset_root(dataset_root, dataset_cache_dir) / "environment_files" / module

    return ArcAgi3Adapter._read_metadata(ArcAgi3Adapter._version_dir(game_dir) / "metadata.json")


class ArcAgi3Adapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        dataset_root: Path | None = None,
        dataset_cache_dir: Path = DEFAULT_DATASET_CACHE_DIR,
        max_actions_multiplier: float = MAX_ACTIONS_BASELINE_MULTIPLIER,
        agent_timeout_sec: float = AGENT_TIMEOUT_SEC,
        split: str = "full",
        **kwargs,
    ):
        """
        Initialize the adapter.

        Args:
            output_dir: The directory to write the generated tasks to.
            limit: The maximum number of tasks to generate.
            overwrite: Whether to overwrite existing tasks.
            task_ids: The task IDs to generate.
            dataset_root: Path to a pre-downloaded arc-agi-3-public HF dataset.
            dataset_cache_dir: Where to download the arc-agi-3-public HF dataset.
            max_actions_multiplier: Per-level action budget as a multiple of the human baseline.
            agent_timeout_sec: Agent timeout written to task.toml.
            split: "full" for every game or "parity" for the 5-task parity subset.
            **kwargs: Additional arguments.
        """
        if split not in ("full", "parity"):
            raise ValueError(f"`split` must be \"full\" or \"parity\", got {split!r}")
        if limit is not None and limit < 1:
            raise ValueError(f"`limit` must be at least 1, got {limit}")
        if not math.isfinite(max_actions_multiplier) or max_actions_multiplier <= 0:
            raise ValueError(f"`max_actions_multiplier` must be greater than 0, got {max_actions_multiplier}")
        if not math.isfinite(agent_timeout_sec) or agent_timeout_sec <= 0:
            raise ValueError(f"`agent_timeout_sec` must be greater than 0, got {agent_timeout_sec}")

        self.output_dir = output_dir
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.dataset_root = Path(dataset_root).resolve() if dataset_root else None
        self.dataset_cache_dir = Path(dataset_cache_dir)
        self.max_actions_multiplier = max_actions_multiplier
        self.agent_timeout_sec = agent_timeout_sec
        self.split = split

    def run(self) -> None:
        """
        Iterate over the input dataset and generate Harbor tasks in self.output_dir.

        <output-dir>/
        ├── <task-id-1>/
        │   └── environment/
        │   │   ├── docker-compose.yaml
        │   │   ├── Dockerfile
        │   │   ├── Dockerfile.game
        │   │   ├── game_server.py
        │   │   ├── play.py
        │   │   └── <module>.py
        │   ├── solution/
        │   │   ├── solve.sh
        │   │   └── actions.jsonl
        │   ├── tests/
        │   │   ├── Dockerfile
        │   │   ├── grade.py
        │   │   ├── test.sh
        │   │   ├── <module>.py
        │   │   └── metadata.json
        │   ├── instruction.md
        │   └── task.toml
        └── ...
        """
        self.dataset_root = resolve_dataset_root(self.dataset_root, self.dataset_cache_dir, self.overwrite)
        logger.info(f"arc-agi-3-public dataset available at {self.dataset_root}")

        games_dir = self.dataset_root / "environment_files"
        game_dirs = sorted(
            (p for p in games_dir.iterdir() if p.is_dir() and not p.name.startswith(".")),
            key=lambda p: p.name,
        )

        if self.split == "parity":
            game_dirs = [g for g in game_dirs if self._task_id(g) in PARITY_TASK_IDS]
            if len(game_dirs) != len(PARITY_TASK_IDS):
                raise ValueError(f"Expected {len(PARITY_TASK_IDS)} parity games, found {len(game_dirs)}")

            missing = [g.name for g in game_dirs if not (self._version_dir(g) / f"{g.name}.py").is_file()]
            if missing:
                raise ValueError(f"Parity games missing their game module: {missing}")

        if self.task_ids:
            wanted = { t.lower() for t in self.task_ids }
            game_dirs = [g for g in game_dirs if self._task_id(g) in wanted]

        if self.limit is not None:
            game_dirs = game_dirs[:self.limit]

        for game_dir in game_dirs:
            self._generate_task(game_dir)

    @staticmethod
    def _version_dir(game_dir: Path) -> Path:
        """Return a game's only version folder (e.g., `ar25/0c556536`)."""
        version_dirs = [p for p in game_dir.iterdir() if p.is_dir() and not p.name.startswith(".")]
        if len(version_dirs) != 1:
            raise ValueError(f"Expected exactly one version folder in {game_dir}, found {sorted(p.name for p in version_dirs)}")

        return version_dirs[0]

    @staticmethod
    def _read_metadata(metadata_file: Path) -> dict:
        try:
            return json.loads(metadata_file.read_text())
        except (OSError, json.JSONDecodeError) as e:
            raise ValueError(f"Could not read {metadata_file}: {e}") from e

    def _task_id(self, game_dir: Path) -> str | None:
        """Return a game's task_id (e.g., `ar25-0c556536`)."""
        metadata_file = self._version_dir(game_dir) / "metadata.json"
        if not metadata_file.is_file():
            logger.debug(f"Skipping {game_dir.name}: missing metadata.json")
            return None

        return _task_id_from_metadata(self._read_metadata(metadata_file))

    def _generate_task(self, game_dir: Path) -> None:
        """Generate one Harbor task from a single game's directory (e.g., `environment_files/ar25`)."""
        module = game_dir.name
        version_dir = self._version_dir(game_dir)
        game_file = version_dir / f"{module}.py"
        metadata_file = version_dir / "metadata.json"

        if not game_file.is_file():
            logger.debug(f"Skipping {module}: missing {module}.py")
            return

        if not metadata_file.is_file():
            logger.debug(f"Skipping {game_dir.name}: missing metadata.json")
            return

        metadata = self._read_metadata(metadata_file)
        task_id = _task_id_from_metadata(metadata)

        baseline_actions = metadata.get("baseline_actions")
        if not baseline_actions or any(not isinstance(h, int) or h <= 0 for h in baseline_actions):
            raise ValueError(f"Could not find positive integer `baseline_actions` in metadata.json for {task_id}")

        out_dir = self.output_dir / task_id
        if out_dir.exists():
            if not self.overwrite:
                logger.debug(f"Skipping {task_id}: already exists at {out_dir}")
                return

            shutil.rmtree(out_dir)

        shutil.copytree(TASK_TEMPLATE_DIR, out_dir)
        shutil.copy2(game_file, out_dir / "environment" / game_file.name)
        shutil.copy2(game_file, out_dir / "tests" / game_file.name)
        shutil.copy2(metadata_file, out_dir / "tests" / "metadata.json")

        oracle_file = ORACLES_DIR / f"{task_id}.jsonl"
        if oracle_file.exists():
            shutil.copy2(oracle_file, out_dir / "solution" / "actions.jsonl")
        else:
            logger.warning(f"No oracle solution available for {task_id}")

        source = game_file.read_text()
        class_match = _GAME_CLASS_PATTERN.search(source)
        if class_match is None:
            raise ValueError(f"Could not find an ARCBaseGame subclass in {game_file}")
        class_name = class_match.group(1)

        tags = metadata.get("tags", [])
        level_action_budgets = [math.ceil(self.max_actions_multiplier * h) for h in baseline_actions]

        module_substitutions = {
            "__MODULE__": module,
            "__CLASS_NAME__": class_name,
        }

        _render_template(
            out_dir / "environment" / "Dockerfile",
            module_substitutions,
        )
        _render_template(
            out_dir / "environment" / "Dockerfile.game",
            module_substitutions,
        )
        _render_template(
            out_dir / "environment" / "game_server.py",
            {
                **module_substitutions,
                "__LEVEL_ACTION_BUDGETS__": json.dumps(level_action_budgets),
            },
        )
        _render_template(
            out_dir / "tests" / "grade.py",
            module_substitutions,
        )
        _render_template(
            out_dir / "instruction.md",
            {"__MAX_ACTIONS_MULTIPLIER__": f"{self.max_actions_multiplier:g}"},
        )
        _render_template(
            out_dir / "task.toml",
            {
                "{task_id}": task_id,
                "{keywords}": json.dumps(sorted({"arc-agi-3", *tags})),
                "{agent_timeout_sec}": str(float(self.agent_timeout_sec)),
            },
        )

        logger.debug(f"Generated task {task_id} at {out_dir}")
