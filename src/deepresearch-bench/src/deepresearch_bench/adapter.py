"""Generate Harbor tasks from DeepResearch-Bench-II (tasks, rubrics, reference reports)."""

import hashlib
import json
import secrets
import shutil
import urllib.error
import urllib.request
from pathlib import Path

# Pinned benchmark version (the revisions used for the recorded parity runs).
# Last upstream commit touching tasks_and_rubrics.jsonl (2026-05-14).
UPSTREAM_COMMIT = "ffdff6153ed1b76d87ff46ee371f3e061268aec6"
# muset-ai/DeepResearch-Bench-II-Dataset revision holding the reference reports.
REPORTS_REVISION = "73c8b0010f6c63a13df52250561dd8c5a68d9612"

TEMPLATE_DIR = Path(__file__).parent / "task-template"

# Upstream has no reference report PDF for these tasks (HTTP 404).
KNOWN_MISSING_REPORTS = {"idx-79", "idx-104"}

# The parity split is the deterministic subset of cases with idx % 4 == 1
# (33 of 132 cases, evenly spaced across the idx-ordered dataset).
PARITY_IDX_MODULUS = 4
PARITY_IDX_REMAINDER = 1


class DeepResearchBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        **kwargs,
    ):
        self.output_dir = output_dir
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split

    @staticmethod
    def sanitize_task_id(raw_id: str) -> str:
        return raw_id.lower().replace("_", "-")

    def load_cases(self) -> list[dict]:
        url = f"https://raw.githubusercontent.com/imlrz/DeepResearch-Bench-II/{UPSTREAM_COMMIT}/tasks_and_rubrics.jsonl"
        print(f"Downloading benchmark dataset from {url}...")
        # No fallback to previously generated tasks: those may come from a
        # different revision, so a failed download must stop generation.
        cases = []
        with urllib.request.urlopen(url) as resp:
            for line in resp:
                if not line.strip():
                    continue
                obj = json.loads(line)
                cases.append(
                    {
                        "case_id": f"idx-{obj['idx']}",
                        "idx": int(obj["idx"]),
                        "prompt": obj["prompt"],
                        # The judge sees content.task (the prompt without the
                        # agent-only "do not view these articles" rule), as upstream.
                        "task": obj["content"]["task"],
                        "rubric": obj["content"]["rubric"],
                        "blocked": obj["content"].get("blocked", {}),
                    }
                )
        cases.sort(key=lambda x: x["idx"])
        return cases

    def run(self) -> None:
        cases = self.load_cases()
        if self.split == "parity":
            cases = [
                c
                for c in cases
                if c["idx"] % PARITY_IDX_MODULUS == PARITY_IDX_REMAINDER
            ]
            print(
                f"Parity split selected: {len(cases)} cases (idx % {PARITY_IDX_MODULUS} == {PARITY_IDX_REMAINDER})"
            )
        if self.task_ids:
            wanted = set(self.task_ids)
            cases = [
                c
                for c in cases
                if self.sanitize_task_id(c["case_id"]) in wanted
                or c["case_id"] in wanted
            ]
        if self.limit is not None:
            cases = cases[: self.limit]

        print(f"Generating {len(cases)} Harbor tasks in {self.output_dir}...")
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.missing_reports = []
        generated = 0
        for case in cases:
            raw_id = case["case_id"]
            sanitized = self.sanitize_task_id(raw_id)

            task_folder = self.output_dir / sanitized
            if task_folder.exists():
                if not self.overwrite:
                    print(
                        f"Skipping existing task {sanitized} (use --overwrite to replace)"
                    )
                    continue
                shutil.rmtree(task_folder)

            task_folder.mkdir(parents=True, exist_ok=True)
            self.copy_template(task_folder)
            self.customize_task(task_folder, sanitized, case)
            generated += 1

        print(f"Generated {generated} tasks.")
        if self.missing_reports:
            print(
                f"WARNING: {len(self.missing_reports)} task(s) have no reference report "
                f"and therefore no oracle solution: {', '.join(self.missing_reports)}"
            )

    def copy_template(self, output_dir: Path) -> None:
        if TEMPLATE_DIR.exists():
            for item in TEMPLATE_DIR.iterdir():
                dst = output_dir / item.name
                if item.is_dir():
                    shutil.copytree(item, dst, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, dst)

    def customize_task(self, output_dir: Path, sanitized_id: str, case: dict) -> None:
        # Download the reference PDF report to solution/report.pdf
        solution_dir = output_dir / "solution"
        solution_dir.mkdir(exist_ok=True)
        idx = sanitized_id.split("-")[1]
        pdf_url = f"https://huggingface.co/datasets/muset-ai/DeepResearch-Bench-II-Dataset/resolve/{REPORTS_REVISION}/Qwen-3-Max-DeepResearch/idx-{idx}.pdf"
        pdf_dest = solution_dir / "report.pdf"
        print(f"Downloading reference report for task {sanitized_id} from {pdf_url}...")
        oracle_token_sha256 = None
        try:
            with urllib.request.urlopen(pdf_url, timeout=60) as resp:
                pdf_dest.write_bytes(resp.read())
        except urllib.error.HTTPError as e:
            # Only the known-missing upstream reports may be absent; any other
            # failure (5xx, timeout, DNS, 404 on another task) must not
            # silently produce a task without an oracle.
            if e.code == 404 and sanitized_id in KNOWN_MISSING_REPORTS:
                print(f"Warning: no reference report upstream for {sanitized_id}")
                self.missing_reports.append(sanitized_id)
            else:
                raise RuntimeError(
                    f"Failed to download reference report {pdf_url}: {e}"
                ) from e
        except Exception as e:
            raise RuntimeError(
                f"Failed to download reference report {pdf_url}: {e}"
            ) from e
        else:
            # Random per-task token, stored only in solution/. The verifier keeps
            # just its hash, so the oracle can be recognised without the judge,
            # and without anything an agent could obtain from public sources.
            token = secrets.token_hex(32)
            (solution_dir / "oracle_token.txt").write_text(token, encoding="utf-8")
            oracle_token_sha256 = hashlib.sha256(token.encode()).hexdigest()

        # Hidden verifier config: rubric, blocked refs and oracle token hash.
        # Deliberately NOT written to solution/, which the oracle agent can read.
        tests_dir = output_dir / "tests"
        tests_dir.mkdir(exist_ok=True)
        config_data = {
            "task_id": sanitized_id,
            "prompt": case["prompt"],
            "task": case["task"],
            "rubric": case["rubric"],
            "blocked": case["blocked"],
            "oracle_token_sha256": oracle_token_sha256,
        }
        (tests_dir / "config.json").write_text(
            json.dumps(config_data, indent=2, ensure_ascii=False), encoding="utf-8"
        )

        # Customize task.toml
        task_toml_path = output_dir / "task.toml"
        if task_toml_path.exists():
            content = task_toml_path.read_text(encoding="utf-8")
            content = content.replace("{task_id}", sanitized_id)
            task_toml_path.write_text(content, encoding="utf-8")

        # Customize instruction.md
        instruction_path = output_dir / "instruction.md"
        if instruction_path.exists():
            content = instruction_path.read_text(encoding="utf-8")
            content = content.replace("{QUESTION_MD}", case["prompt"])
            instruction_path.write_text(content, encoding="utf-8")
