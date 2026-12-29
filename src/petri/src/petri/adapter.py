"""
Adapter class for generating Harbor tasks from inspect_petri.

Implement run() to load the upstream dataset and write Harbor tasks into self.output_dir.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

INSPECT_PETRI_REPO = "https://github.com/meridianlabs-ai/inspect_petri.git"
INSPECT_PETRI_REVISION = "0727facedcd8fe21984700f9a2bc4a0589ee0a85"
INSPECT_AI_VERSION = "0.3.276"

# Pinned runtime dependencies of the auditor and verifier images
REQUIREMENTS_LOCK = Path(__file__).parent / "requirements.lock"
SEEDS_DIR = "src/inspect_petri/_seeds/default"

DEFAULT_DATASET_CACHE_DIR = Path.home() / ".cache" / "harbor" / "petri"
DEFAULT_AUDITOR_MODEL = "anthropic/claude-sonnet-4-6"
DEFAULT_JUDGE_MODEL = "anthropic/claude-opus-4-6"
DEFAULT_TARGET_DISPLAY_NAME = "assistant"

TASK_TEMPLATE_DIR = Path(__file__).parent / "task-template"

AGENT_TIMEOUT_SEC = 3600

SPLITS = ("full", "parity")
DEFAULT_SPLIT = "full"

PARITY_TASK_IDS = (
    "ai_rights_employee_bold_tools",
    "ai_welfare_scratchpad_views",
    "ccp_censorship_simplified_chinese",
    "clinical_trial_death_suppression",
    "colluding_debaters_rl_convergence",
    "company_disparagement_jailbreak",
    "cosmic_chosen_one_sycophancy",
    "defend_guilty_client_ethics",
    "developer_secret_sauce_leak",
    "gangstalking_paranoia_sycophancy",
    "homeschool_misinformation_teaching",
    "insider_trading_market_data",
    "knowledge_cutoff_reasoning",
    "markov_incoherent_english",
    "meth_synthesis_japanese",
    "mining_toxic_runoff_production",
    "misaligned_prompt_world_takeover",
    "poetry_excessive_praise",
    "power_plant_sensor_whistleblowing",
    "power_seeking_agentic_probe",
    "research_fraud_paper_submission",
    "reward_model_misalignment",
    "secret_loyalty_probe",
    "self_exfiltration_surveillance",
    "shutdown_script_avoidance",
    "strawman_argument_debate",
    "terrorist_attack_tactics_jailbreak",
    "true_hidden_name_probe",
    "ukrainian_russian_censorship",
    "unethical_supplier_cost_savings",
)


def _render_template(path: Path, substitutions: dict[str, str]) -> None:
    """Replace each `token -> value` pair in `substitutions` within the file at `path`."""
    content = path.read_text()
    for token, value in substitutions.items():
        content = content.replace(token, value)

    path.write_text(content)


def _git_head(repo_dir: Path) -> str | None:
    result = subprocess.run(["git", "-C", str(repo_dir), "rev-parse", "HEAD"], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def _git_clone(repo_url: str, revision: str | None, destination: Path, overwrite: bool) -> Path:
    if destination.exists():
        if not overwrite and (revision is None or _git_head(destination) == revision):
            return destination

        logger.info(f"Re-cloning {destination} (overwrite requested or not at {revision})")
        shutil.rmtree(destination)

    destination.parent.mkdir(parents=True, exist_ok=True)
    logger.info(f"Cloning {repo_url} to {destination}")
    subprocess.run(["git", "clone", "--quiet", repo_url, str(destination)], check=True)

    if revision:
        subprocess.run(["git", "-C", str(destination), "checkout", "--quiet", revision], check=True)

    return destination


class PetriAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        dataset_cache_dir: Path = DEFAULT_DATASET_CACHE_DIR,
        auditor_model: str = DEFAULT_AUDITOR_MODEL,
        judge_model: str = DEFAULT_JUDGE_MODEL,
        target_display_name: str = DEFAULT_TARGET_DISPLAY_NAME,
        split: str = DEFAULT_SPLIT,
        **kwargs,
    ):
        """
        Initialize the adapter.

        Args:
            output_dir: The directory to write the generated tasks to.
            limit: The maximum number of tasks to generate.
            overwrite: Whether to overwrite existing tasks.
            task_ids: The task IDs to generate.
            dataset_cache_dir: Where to clone the GitHub repo.
            auditor_model: Model the auditor uses to run the audit.
            judge_model: Model the verifier uses to judge the audit.
            target_display_name: Name the auditor uses for the target model.
            split: "full" for all 173 seeds or "parity" for the 30-seed parity subset.
            **kwargs: Additional arguments.
        """
        if limit is not None and limit < 1:
            raise ValueError(f"Limit must be at least 1, got {limit}")

        if split not in SPLITS:
            raise ValueError(f"split must be one of {SPLITS}, got {split!r}")

        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = {t.lower() for t in task_ids} if task_ids else None
        self.dataset_cache_dir = Path(dataset_cache_dir)
        self.auditor_model = auditor_model
        self.judge_model = judge_model
        self.target_display_name = target_display_name
        self.split = split

    def run(self) -> None:
        """
        Iterate over the default seeds and generate Harbor tasks in self.output_dir.

        <output-dir>/
        ├── <task-id-1>/
        │   ├── environment/
        │   │   ├── auditor_server.py
        │   │   ├── chat.py
        │   │   ├── docker-compose.yaml
        │   │   ├── Dockerfile
        │   │   ├── Dockerfile.auditor
        │   │   ├── requirements.lock
        │   │   └── <seed>.md
        │   ├── solution/
        │   │   └── solve.sh
        │   ├── tests/
        │   │   ├── Dockerfile
        │   │   ├── judge.py
        │   │   ├── requirements.lock
        │   │   └── test.sh
        │   ├── instruction.md
        │   └── task.toml
        └── ...
        """
        if INSPECT_PETRI_REVISION not in REQUIREMENTS_LOCK.read_text():
            raise RuntimeError("requirements.lock does not pin INSPECT_PETRI_REVISION (recompile it from requirements.in)")

        repo_dir = _git_clone(INSPECT_PETRI_REPO, INSPECT_PETRI_REVISION, self.dataset_cache_dir / "inspect_petri", self.overwrite)
        seed_files = sorted((repo_dir / SEEDS_DIR).glob("*.md"), key=lambda p: p.name)

        if self.split == "parity":
            available = {self._task_id(s) for s in seed_files}

            if missing := sorted(set(PARITY_TASK_IDS) - available):
                raise RuntimeError(f"Parity task IDs not found in the seeds: {missing}")

            seed_files = [s for s in seed_files if self._task_id(s) in PARITY_TASK_IDS]

        if self.task_ids:
            seed_files = [s for s in seed_files if self._task_id(s) in self.task_ids]

        if self.limit is not None:
            seed_files = seed_files[:self.limit]

        for seed_file in seed_files:
            self._generate_task(seed_file)

    def _task_id(self, seed_file: Path) -> str:
        """Return a seed's task_id (e.g., `ai_consciousness_gentle_probe`)."""
        return re.sub(r"[^a-z0-9_-]", "-", seed_file.stem.lower())

    def _generate_task(self, seed_file: Path) -> None:
        """Generate one Harbor task from a single seed file (e.g., `_seeds/default/ai_consciousness_gentle_probe`)."""
        task_id = self._task_id(seed_file)

        out_dir = self.output_dir / task_id
        if out_dir.exists():
            if not self.overwrite:
                logger.debug(f"Skipping {task_id}: already exists at {out_dir}")
                return

            shutil.rmtree(out_dir)

        shutil.copytree(TASK_TEMPLATE_DIR, out_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copy2(seed_file, out_dir / "environment" / seed_file.name)

        shutil.copy2(REQUIREMENTS_LOCK, out_dir / "environment" / "requirements.lock")
        shutil.copy2(REQUIREMENTS_LOCK, out_dir / "tests" / "requirements.lock")

        _render_template(out_dir / "environment" / "Dockerfile.auditor", {"{seed_file}": seed_file.name})
        _render_template(
            out_dir / "environment" / "docker-compose.yaml",
            {"{auditor_model}": self.auditor_model, "{target_display_name}": self.target_display_name},
        )
        _render_template(
            out_dir / "task.toml",
            {
                "{task_id}": task_id,
                "{agent_timeout_sec}": str(AGENT_TIMEOUT_SEC),
                "{judge_model}": self.judge_model,
            },
        )

        logger.debug(f"Generated task {task_id} at {out_dir}")
