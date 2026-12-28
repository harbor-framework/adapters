"""Generate Harbor tasks from GDP.pdf (100 expert prompts over professional PDFs)."""

from __future__ import annotations

import hashlib
import json
import logging
import random
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import pyarrow.parquet as pq
from huggingface_hub import hf_hub_download

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).parent / "task-template"

# Surge AI's own repo (surgeai/GDP.pdf) is no longer reachable. This is a
# Hugging Face "Duplicate" of it taken on 2026-09-08, which is the newest
# Surge version we found (it fixes the prompt of task efb22c1d).
HF_REPO = "cloudybean/GDP.pdf"
HF_REVISION = "1b73b865da6be76dca2e4f3ad66a53d6709ac9f5"
PARQUET_SHA256 = "c630e8ff254952eb54b89e180311aba5f4e599ce050d056994c75f94a3ff1644"

# Tasks left out of the generated dataset. Names are still assigned over all
# 100 tasks, so every other task keeps its name.
EXCLUDED_TASKS = {
    # legal-03: two rubric points each require the response to identify "only"
    # one of the two lists the question asks for (16(a)/(b) vs 13(a)/(b),
    # 15(a)/(b) and the page 7 rules). The judge sees one point at a time, so
    # any complete answer fails one of them; no response can reach all_pass.
    "3c825f54-77c8-40b5-8bc3-e43c55b68999",
}

# Parity subset (`--split parity`): 3 tasks per domain, sampled with one
# random.Random(PARITY_SEED) over the domains in sorted order.
PARITY_SEED = 0
PARITY_PER_DOMAIN = 3

# Matches the rubric text columns, e.g. "rubric - 12. criterion".
_RUBRIC_RE = re.compile(r"rubric\s*-\s*(\d+)\.\s*criterion", re.IGNORECASE)

# The pinned parquet has 30 rubric columns, and every task fills 3 to 30 of them.
MAX_RUBRIC_POINTS = 30


@dataclass
class GdpPdfTask:
    task_id: str
    domain: str
    prompt: str
    pdf_path: str
    rubrics: list[dict[str, str]]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _rubrics_from_row(row: dict) -> list[dict[str, str]]:
    """Collect the non-empty `rubric - N. criterion` columns, ordered by N."""
    found = []
    for column, value in row.items():
        match = _RUBRIC_RE.fullmatch(str(column).strip())
        if match and value not in (None, ""):
            found.append((int(match.group(1)), str(value)))
    found.sort()
    return [{"id": f"r{n}", "criterion": text} for n, text in found]


def _check_rubric_counts(tasks: list[GdpPdfTask]) -> None:
    """Fail generation if a task parsed no rubric points or more than the schema holds.

    An empty rubric.json would make every trial of that task a verifier error
    (grader.summarize has nothing to score), so stop here instead.
    """
    bad = [
        f"{t.task_id} ({len(t.rubrics)})"
        for t in tasks
        if not 1 <= len(t.rubrics) <= MAX_RUBRIC_POINTS
    ]
    if bad:
        raise RuntimeError(
            f"Expected 1-{MAX_RUBRIC_POINTS} rubric points per task; got: {', '.join(bad)}"
        )


class GdpPdfAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        oracle_dir: Path | None = None,
        split: str = "full",
        **kwargs,
    ):
        if split not in ("full", "parity"):
            raise ValueError(f"unknown split {split!r}; use 'full' or 'parity'")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = set(task_ids) if task_ids else None
        self.oracle_dir = Path(oracle_dir) if oracle_dir else None
        self.split = split

    def _download(self, filename: str) -> Path:
        try:
            return Path(
                hf_hub_download(
                    repo_id=HF_REPO,
                    filename=filename,
                    repo_type="dataset",
                    revision=HF_REVISION,
                )
            )
        except Exception as e:
            raise RuntimeError(f"Could not download {filename} from {HF_REPO}") from e

    def load_tasks(self) -> list[GdpPdfTask]:
        parquet = self._download("data.parquet")
        if _sha256(parquet) != PARQUET_SHA256:
            raise RuntimeError(f"{parquet} does not match the pinned sha256")
        tasks = [
            GdpPdfTask(
                task_id=row["task_id"],
                domain=row["domain"],
                prompt=row["prompt"],
                pdf_path=row["pdf_path"],
                rubrics=_rubrics_from_row(row),
            )
            for row in pq.read_table(parquet).to_pylist()
        ]
        if len(tasks) != 100 or len({t.task_id for t in tasks}) != 100:
            raise RuntimeError(f"Expected 100 unique tasks, found {len(tasks)}")
        _check_rubric_counts(tasks)
        return tasks

    @staticmethod
    def harbor_names(tasks: list[GdpPdfTask]) -> dict[str, str]:
        """Map upstream task_id to a stable name like `hr-03`.

        Numbering follows the sorted upstream ids inside each domain, so names
        stay the same across runs without exposing the upstream ids.
        """
        names = {}
        by_domain: dict[str, list[str]] = {}
        for task in tasks:
            by_domain.setdefault(_slug(task.domain), []).append(task.task_id)
        for domain, ids in by_domain.items():
            for i, task_id in enumerate(sorted(ids), start=1):
                names[task_id] = f"{domain}-{i:02d}"
        return names

    @staticmethod
    def parity_names(names: list[str]) -> set[str]:
        """The parity subset: PARITY_PER_DOMAIN names from each domain.

        `names` are the Harbor names of the generated (non-excluded) tasks.
        """
        by_domain: dict[str, list[str]] = {}
        for name in names:
            by_domain.setdefault(re.sub(r"-\d+$", "", name), []).append(name)
        rng = random.Random(PARITY_SEED)
        picked: set[str] = set()
        for domain in sorted(by_domain):
            picked.update(rng.sample(sorted(by_domain[domain]), PARITY_PER_DOMAIN))
        return picked

    def _oracle_answer(self, task: GdpPdfTask, name: str | None = None) -> str | None:
        """The task's oracle answer from `oracle_dir`, or None.

        Accepts the published dataset's layout (`<name>/solution/answer.md`, so
        `--oracle-dir <harbor-datasets>/datasets/gdp-pdf` reuses the tested answers),
        `<name>.md`, or `<upstream task_id>.md` as scripts/build_oracle.py writes it.
        """
        if self.oracle_dir is None:
            return None
        candidates = [self.oracle_dir / f"{task.task_id}.md"]
        if name is not None:
            candidates[:0] = [self.oracle_dir / name / "solution" / "answer.md", self.oracle_dir / f"{name}.md"]
        for path in candidates:
            if path.is_file():
                return path.read_text(encoding="utf-8")
        return None

    def _render(self, path: Path, **values: str) -> None:
        text = path.read_text(encoding="utf-8")
        for key, value in values.items():
            text = text.replace("{" + key + "}", value)
        path.write_text(text, encoding="utf-8")

    def generate_task(self, task: GdpPdfTask, name: str, answer: str | None) -> bool:
        """Write one task; False if it was skipped because it already exists."""
        task_dir = self.output_dir / name
        if task_dir.exists():
            if not self.overwrite:
                logger.info("Skipping %s (exists; use --overwrite)", name)
                return False

        # Fetch the PDF before touching task_dir, so a failed download leaves no
        # partial task behind (and an --overwrite keeps the old one).
        pdf = self._download(task.pdf_path)
        if task_dir.exists():
            shutil.rmtree(task_dir)
        shutil.copytree(TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copyfile(pdf, task_dir / "environment" / "document.pdf")

        # Surge's prompt is kept word for word; only the file locations are added.
        self._render(task_dir / "instruction.md", prompt=task.prompt.strip())
        self._render(
            task_dir / "task.toml",
            task_name=name,
            domain=_slug(task.domain),
        )
        (task_dir / "tests" / "rubric.json").write_text(
            json.dumps(task.rubrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

        solve = task_dir / "solution" / "solve.sh"
        if answer is None:
            logger.warning("No oracle answer for %s; solve.sh will fail", name)
            answer = ""
        (task_dir / "solution" / "answer.md").write_text(answer, encoding="utf-8")
        solve.chmod(0o755)
        (task_dir / "tests" / "test.sh").chmod(0o755)
        return True

    def run(self) -> None:
        tasks = self.load_tasks()
        names = self.harbor_names(tasks)
        if self.task_ids is not None:
            known = set(names.values()) | {t.task_id for t in tasks}
            unknown = sorted(self.task_ids - known)
            if unknown:
                raise ValueError(f"unknown task id(s): {', '.join(unknown)}")
            excluded = sorted(
                names[t.task_id] for t in tasks
                if t.task_id in EXCLUDED_TASKS and (names[t.task_id] in self.task_ids or t.task_id in self.task_ids)
            )
            if excluded:
                logger.warning("Not generating excluded task(s): %s (see README)", ", ".join(excluded))

        selected = [
            t
            for t in sorted(tasks, key=lambda t: names[t.task_id])
            if t.task_id not in EXCLUDED_TASKS
            and (
                self.task_ids is None
                or names[t.task_id] in self.task_ids
                or t.task_id in self.task_ids
            )
        ]
        if self.split == "parity":
            parity = self.parity_names(
                [names[t.task_id] for t in tasks if t.task_id not in EXCLUDED_TASKS]
            )
            selected = [t for t in selected if names[t.task_id] in parity]
        if self.limit is not None:
            selected = selected[: self.limit]

        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = sum(
            self.generate_task(task, names[task.task_id], self._oracle_answer(task, names[task.task_id]))
            for task in selected
        )
        skipped = len(selected) - written
        logger.info(
            "Wrote %d tasks to %s%s", written, self.output_dir,
            f" ({skipped} skipped because they exist; use --overwrite)" if skipped else "",
        )
