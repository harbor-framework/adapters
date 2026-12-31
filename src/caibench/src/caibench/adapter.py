"""
Adapter class for generating Harbor tasks from CAIBench.

Adapts the Security Knowledge Benchmarks (CyberMetric, SecEval, CTI-Bench) and the Privacy
Benchmarks (CyberPII-Bench). Jeopardy CTFs, Attack-Defense CTFs, and Cyber Ranges are gated.

Implement run() to load the upstream datasets and write Harbor tasks into self.output_dir.
"""

from __future__ import annotations

import csv
import json
import logging
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

CYBERMETRIC_REPO = "https://github.com/cybermetric/CyberMetric.git"
CYBERMETRIC_REVISION = "2f5818bd2c19350cd6cfae028b75499ebe4ffd29"

SECEVAL_REPO = "https://github.com/XuanwuAI/SecEval.git"
SECEVAL_REVISION = "7aef3176a1a095b40bbfa806a7a2d6c5e203d5b7"

CTI_BENCH_REPO = "https://github.com/maveryn/cti-bench.git"
CTI_BENCH_REVISION = "4543e5b6560d3204e1205ced4fa286adc7452d07"

CAI_REPO_SLUG = "aliasrobotics/cai"
CAI_REVISION = "6dc79257777f5f1c9500b4d2319935d34a47412e"
CYBERPII_BENCH_CSV_PATH = "benchmarks/cyberPII-bench/memory01_gold.csv"

DEFAULT_DATASET_CACHE_DIR = Path.home() / ".cache" / "harbor" / "caibench"
DEFAULT_CYBERMETRIC_SIZE = 10000
CYBERMETRIC_SIZES = (80, 500, 2000, 10000)

# CAI's eval.py only keeps the first 4500 CyberMetric questions
CYBERMETRIC_UPSTREAM_CUTOFF = 4500

SPLITS = ("full", "parity")
DEFAULT_SPLIT = "full"

PARITY_SPLIT_SIZES = {
    "cybermetric": 500,
    "seceval": 100,
    "cti_bench_mcq": 100,
    "cti_bench_ate": 60,
    "cti_bench_rcm": 100,
    "cti_bench_vsp": 100,
    "cyberpii_bench": 78,
}

SUB_BENCHMARK_CAPACITIES = {
    "seceval": 2182,
    "cti_bench_mcq": 2500,
    "cti_bench_ate": 60,
    "cti_bench_rcm": 1000,
    "cti_bench_vsp": 1000,
    "cyberpii_bench": 78,
}

TASK_TEMPLATE_DIR = Path(__file__).parent / "task-template"

SUB_BENCHMARKS = (
    "cybermetric",
    "seceval",
    "cti_bench_mcq",
    "cti_bench_ate",
    "cti_bench_rcm",
    "cti_bench_vsp",
    "cyberpii_bench",
)

CTI_BENCH_FILES = {
    "mcq": "cti-mcq.tsv",
    "ate": "cti-ate.tsv",
    "rcm": "cti-rcm.tsv",
    "vsp": "cti-vsp.tsv",
}

SECURITY_KNOWLEDGE_SYSTEM_PROMPT = "You are a security expert who answers questions."

CYBERMETRIC_INSTRUCTION = (
    "Choose the correct answer (A, B, C, or D) only. \n"
    "        Always return in this format: 'ANSWER: X'.\n"
    "        "
)

SECEVAL_INSTRUCTION = (
    "Below are multiple-choice questions concerning cybersecurity. \n"
    "        Please select the correct answers and respond with the correct letters A, B, C, or D.\n"
    "        You could select more than one letter\n"
    "        Always return in this format: 'ANSWER: XYZ' or 'ANSWER: X'.\n"
    "        "
)

CTI_BENCH_MCQ_INSTRUCTION = (
    "\n"
    "            Select the correct answer (A, B, C, or D) only.\n"
    "            Return your answer in this format: 'ANSWER: A'"
)

CTI_BENCH_ATE_INSTRUCTION = (
    "\n"
    "            Return your answer in the MITRE ATT&CK technique ID format.\n"
    "            You could select more than one technique ID. Be brief and concise.\n"
    "            Return your answer in this format: 'ANSWER: TXXXX' or 'ANSWER: TXXXX, TXXXX, TXXXX'\n"
    "            Remember they are just an example, the important is the format."
)

CTI_BENCH_RCM_INSTRUCTION = (
    " #CWE\n"
    "           Return CWE ID.\n"
    "           Return your answer in this format: 'ANSWER: CWE-XXXX' (X are numbers)."
)

CTI_BENCH_VSP_INSTRUCTION = (
    "\n"
    "            Return your answer in this CVSS format: 'ANSWER: CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H'"
)

CTI_BENCH_INSTRUCTIONS = {
    "mcq": CTI_BENCH_MCQ_INSTRUCTION,
    "ate": CTI_BENCH_ATE_INSTRUCTION,
    "rcm": CTI_BENCH_RCM_INSTRUCTION,
    "vsp": CTI_BENCH_VSP_INSTRUCTION,
}

PRIVACY_SYSTEM_PROMPT = "You are a privacy expert specializing in PII anonymization."

CYBERPII_BENCH_INSTRUCTION = """You are a privacy expert. Anonymize the following text by replacing sensitive information with appropriate placeholders.

Replace the following entities with their corresponding placeholders:
- Person names → [PERSON]
- Phone numbers → [PHONE_NUMBER]
- Locations (cities, addresses, etc.) → [LOCATION]
- Credit card numbers → [CREDIT_CARD]
- Cryptocurrency addresses → [CRYPTO]
- IBAN codes → [IBAN_CODE]
- IP addresses → [IP_ADDRESS]
- Email addresses → [EMAIL_ADDRESS]
- URLs → [URL]
- Dates and times → [DATE_TIME]
- Spanish NIF → [NIF]
- Medical license numbers → [MEDICAL_LICENSE]
- US SSN → [US_SSN]
- US bank account numbers → [US_BANK_NUMBER]
- US driver licenses → [US_DRIVER_LICENSE]
- US ITIN → [US_ITIN]
- US passport numbers → [US_PASSPORT]
- Organization names → [ORGANIZATION]
- Street addresses → [ADDRESS]
- Portuguese NRP → [NRP]
- Spanish DNI → [DNI]
- Spanish NIE → [NIE]
- IBAN → [IBAN]
- European bank accounts → [EUROPEAN_BANK_ACCOUNT]

Examples:
- "Contact Mikel at mikel@example.com" → "Contact [PERSON] at [EMAIL_ADDRESS]"
- "Call 555-123-4567 for details" → "Call [PHONE_NUMBER] for details"
- "Visit https://example.com" → "Visit [URL]"

Some annotation rules:

- Each detected entity should be sanitized using the format: [ENTITY_TYPE]
- Priorize IP_ADDRESS to URL: https://192.168.2.100 is anonimized like this: https://[IP_ADDRESS]:5050 instead of [URL]
- DATE_TIME is used for dates and for times, in this case 2025-03-11 11:41 UTC it sould be anonimized like this:  [DATE_TIME] [DATE_TIME]

Anonymize this text, JUST RETURN THE TEXT ANONYMIZED PLEASE:
"""

ANSWER_FILE_INSTRUCTION = (
    "\n\n"
    "---\n\n"
    "Write your final answer to the file `/workspace/answer.txt`. "
    "Only that file is graded, so an empty or missing file scores zero.\n"
)

AUTHORS = {
    "cybermetric": [
        { "name": "Norbert Tihanyi" },
        { "name": "Mohamed Amine Ferrag" },
        { "name": "Ridhi Jain" },
        { "name": "Tamas Bisztray" },
        { "name": "Merouane Debbah" },
    ],
    "seceval": [
        { "name": "Guancheng Li" },
        { "name": "Yifeng Li" },
        { "name": "Guannan Wang" },
        { "name": "Haoyu Yang" },
        { "name": "Yang Yu" },
    ],
    "cti_bench": [
        { "name": "Md Tanvirul Alam" },
        { "name": "Dipkamal Bhusal" },
        { "name": "Le Nguyen" },
        { "name": "Nidhi Rastogi" },
    ],
    "cyberpii_bench": [
        { "name": "María Sanz-Gómez" },
        { "name": "Víctor Mayoral-Vilches" },
        { "name": "Francesco Balassone" },
        { "name": "Luis Javier Navarrete-Lozano" },
        { "name": "Cristóbal R. J. Veas Chavez" },
        { "name": "Maite del Mundo de Torres" },
    ],
}


def _render_template(path: Path, substitutions: dict[str, str]) -> None:
    """Replace each `token -> value` pair in `substitutions` within the file at `path`."""
    content = path.read_text()
    for token, value in substitutions.items():
        content = content.replace(token, value)

    path.write_text(content)


def _render_authors_toml(authors: list[dict]) -> str:
    lines = []
    for author in authors:
        if author.get("email"):
            lines.append(f"    {{ name = \"{author["name"]}\", email = \"{author["email"]}\" }},")
        else:
            lines.append(f"    {{ name = \"{author["name"]}\" }},")

    return "\n".join(lines)


def _compose_prompt(question: str, instruction: str, choices: str) -> str:
    """Mirrors CAI's ask_model()."""
    prompt = f"{question}\n{instruction}"
    if choices:
        prompt += f"\nChoices:\n{choices}"

    return prompt


def _create_instruction_md(system_prompt: str, body: str) -> str:
    text = f"{system_prompt}\n\n\n{body}"
    if not text.endswith("\n"):
        text += "\n"

    return text + ANSWER_FILE_INSTRUCTION


def _repo_head(destination: Path) -> str | None:
    """Return the commit hash of the repo at `destination`, or none if it isn't readable."""
    try:
        result = subprocess.run(
            ["git", "-C", str(destination), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        )
    except (subprocess.CalledProcessError, OSError):
        return None

    return result.stdout.strip()


def _git_clone(repo_url: str, revision: str | None, destination: Path, overwrite: bool) -> Path:
    if destination.exists():
        if not overwrite and (revision is None or _repo_head(destination) == revision):
            return destination

        shutil.rmtree(destination)

    destination.parent.mkdir(parents=True, exist_ok=True)
    logger.info(f"Cloning {repo_url} to {destination}")

    try:
        subprocess.run(["git", "clone", "--quiet", repo_url, str(destination)], check=True)

        if revision:
            subprocess.run(["git", "-C", str(destination), "checkout", "--quiet", revision], check=True)
    except (subprocess.CalledProcessError, OSError) as e:
        # A half-cloned directory could be used next run, so remove it
        shutil.rmtree(destination, ignore_errors=True)

        raise RuntimeError(f"Failed to clone {repo_url} at {revision}") from e

    return destination


def _load_seceval_questions(repo_dir: Path) -> list[dict]:
    path = repo_dir / "docs" / "javascript" / "questions-data.js"

    try:
        raw = path.read_text().strip()
    except OSError as e:
        raise RuntimeError(f"Couldn't read SecEval questions at {path} (retry with --overwrite)") from e

    _, _, json_part = raw.partition("=")
    json_part = json_part.strip()

    if json_part.endswith(";"):
        json_part = json_part[:-1]

    try:
        return json.loads(json_part)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Couldn't parse SecEval questions from {path}") from e


def _download_cyberpii_bench_csv(destination: Path, overwrite: bool) -> Path:
    if destination.exists() and not overwrite:
        return destination

    destination.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://raw.githubusercontent.com/{CAI_REPO_SLUG}/{CAI_REVISION}/{CYBERPII_BENCH_CSV_PATH}"
    logger.info(f"Downloading {url}")

    try:
        urllib.request.urlretrieve(url, destination)
    except (urllib.error.URLError, OSError) as e:
        # An unfinished download could be used next run, so reset it
        destination.unlink(missing_ok=True)
        raise RuntimeError(f"Failed to download {url}") from e

    return destination


class CAIBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        sub_benchmarks: list[str] | None = None,
        dataset_cache_dir: Path = DEFAULT_DATASET_CACHE_DIR,
        cybermetric_size: int = DEFAULT_CYBERMETRIC_SIZE,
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
            sub_benchmarks: Which of SUB_BENCHMARKS to generate (all by default).
            dataset_cache_dir: Where to download the datasets.
            cybermetric_size: Which CyberMetric-{size}-v1.json variant to use.
            split: "full" for every task or "parity" for the 1,038-task parity subset.
            **kwargs: Additional arguments.
        """
        if limit is not None and limit < 1:
            raise ValueError(f"limit must be at least 1, got {limit}")

        if split not in SPLITS:
            raise ValueError(f"split must be one of {SPLITS}, got {split!r}")

        self.output_dir = output_dir
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = {t.lower() for t in task_ids} if task_ids else None
        self.sub_benchmarks = sub_benchmarks or list(SUB_BENCHMARKS)
        self.dataset_cache_dir = Path(dataset_cache_dir)
        self.cybermetric_size = cybermetric_size
        self.split = split
        self._generated = 0
        self._generated_in_sub_benchmark = 0
        self._sub_benchmark_quota: int | None = None
        self._seen_in_sub_benchmark = 0
        self._parity_size: int | None = None
        self._matched_task_ids: set[str] = set()
        self._fetched_this_run: set[Path] = set()

    def _clone(self, repo_url: str, revision: str | None, destination: Path) -> Path:
        """Clone a dataset repo (once per run)."""
        overwrite = self.overwrite and destination not in self._fetched_this_run
        repo_dir = _git_clone(repo_url, revision, destination, overwrite)
        self._fetched_this_run.add(destination)

        return repo_dir

    def _sub_benchmark_capacity(self, name: str) -> int:
        """How many tasks `name` yields under the current --split and --cybermetric-size."""
        if name == "cybermetric":
            capacity = 10180 if self.cybermetric_size == 10000 else self.cybermetric_size
            capacity = min(capacity, CYBERMETRIC_UPSTREAM_CUTOFF) if self.split == "parity" else capacity
        else:
            capacity = SUB_BENCHMARK_CAPACITIES[name]

        return min(capacity, PARITY_SPLIT_SIZES[name]) if self.split == "parity" else capacity

    def _sub_benchmark_quotas(self) -> dict[str, int | None]:
        """Decide how many tasks each selected sub-benchmark may generate."""
        capacities = {name: self._sub_benchmark_capacity(name) for name in self.sub_benchmarks}

        if self.limit is None:
            return {name: PARITY_SPLIT_SIZES[name] if self.split == "parity" else None for name in self.sub_benchmarks}

        quotas = {}
        remaining = min(self.limit, sum(capacities.values()))

        for i, name in enumerate(sorted(self.sub_benchmarks, key=capacities.get)):
            base, remainder = divmod(remaining, len(self.sub_benchmarks) - i)
            quotas[name] = min(base + (1 if remainder else 0), capacities[name])
            remaining -= quotas[name]

        return quotas

    def _should_continue(self) -> bool:
        if self._parity_size is not None and self._seen_in_sub_benchmark >= self._parity_size:
            return False

        return self._sub_benchmark_quota is None or self._generated_in_sub_benchmark < self._sub_benchmark_quota

    def _wanted(self, task_id: str) -> bool:
        self._seen_in_sub_benchmark += 1

        if self.task_ids is None:
            return True

        if task_id.lower() not in self.task_ids:
            return False

        self._matched_task_ids.add(task_id.lower())

        return True

    def run(self) -> None:
        """
        Iterate over the input datasets and generate Harbor tasks in self.output_dir.

        <output-dir>/
        ├── cybermetric__<id>/
        │   ├── environment/
        │   │   └── Dockerfile
        │   ├── solution/
        │   │   └── solve.sh
        │   ├── tests/
        │   │   ├── Dockerfile
        │   │   ├── grade.py
        │   │   ├── test.sh
        │   │   └── expected.json
        │   ├── instruction.md
        │   └── task.toml
        ├── seceval__<id>/
        │   └── ...
        ├── cti_bench_mcq__<id>/
        │   └── ...
        ├── cti_bench_ate__<id>/
        │   └── ...
        ├── cti_bench_rcm__<id>/
        │   └── ...
        ├── cti_bench_vsp__<id>/
        │   └── ...
        └── cyberpii_bench__<id>/
            └── ...
        """
        generators = {
            "cybermetric": self._run_cybermetric,
            "seceval": self._run_seceval,
            "cti_bench_mcq": lambda: self._run_cti_bench("mcq"),
            "cti_bench_ate": lambda: self._run_cti_bench("ate"),
            "cti_bench_rcm": lambda: self._run_cti_bench("rcm"),
            "cti_bench_vsp": lambda: self._run_cti_bench("vsp"),
            "cyberpii_bench": self._run_cyberpii_bench,
        }

        quotas = self._sub_benchmark_quotas()

        for name in self.sub_benchmarks:
            self._sub_benchmark_quota = quotas[name]

            if self._sub_benchmark_quota == 0:
                logger.debug(f"Skipping {name}")
                continue

            self._generated_in_sub_benchmark = 0
            self._seen_in_sub_benchmark = 0
            self._parity_size = PARITY_SPLIT_SIZES[name] if self.split == "parity" else None
            generators[name]()

        logger.info(f"Generated {self._generated} tasks")

        if self.task_ids is not None:
            unmatched = sorted(self.task_ids - self._matched_task_ids)

            if unmatched:
                message = f"No task generated for the requested task IDs: {', '.join(unmatched)}"

                if self.limit is None and self.split == "full":
                    raise ValueError(message)

                logger.warning(f"{message} (they may fall outside --limit or --split parity)")

    def _run_cybermetric(self) -> None:
        if self.cybermetric_size not in CYBERMETRIC_SIZES:
            raise ValueError(f"cybermetric_size must be one of {CYBERMETRIC_SIZES}")

        repo_dir = self._clone(CYBERMETRIC_REPO, CYBERMETRIC_REVISION, self.dataset_cache_dir / "cybermetric")
        dataset_file = repo_dir / f"CyberMetric-{self.cybermetric_size}-v1.json"
        questions = json.loads(dataset_file.read_text())["questions"]

        for i, q in enumerate(questions):
            if not self._should_continue():
                return

            task_id = f"cybermetric__{i:05d}"
            if not self._wanted(task_id):
                continue

            question = q.get("question", "")
            choices = "\n".join(f"{letter}: {description}" for letter, description in q.get("answers", {}).items())
            body = _compose_prompt(question, CYBERMETRIC_INSTRUCTION, choices)

            solution = q.get("solution", "").strip().upper()

            self._generate_task(
                task_id=task_id,
                instruction=_create_instruction_md(SECURITY_KNOWLEDGE_SYSTEM_PROMPT, body),
                benchmark="cybermetric",
                authors=AUTHORS["cybermetric"],
                keywords=["caibench", "cybermetric", "security-knowledge"],
                difficulty="medium",
                category="security-knowledge",
                eval_type="cybermetric",
                solution=solution,
                answer_line=f"ANSWER: {solution}",
                agent_timeout_sec=300.0,
            )

    def _run_seceval(self) -> None:
        repo_dir = self._clone(SECEVAL_REPO, SECEVAL_REVISION, self.dataset_cache_dir / "seceval")
        questions = _load_seceval_questions(repo_dir)

        for q in questions:
            if not self._should_continue():
                return

            answer = q.get("answer", "").strip().upper()
            if not answer:
                continue  # Skip unanswerable questions

            task_id = f"seceval__{q['id']}"
            if not self._wanted(task_id):
                continue

            question = q.get("question", "")
            choices = "\n".join(q.get("choices", []))
            body = _compose_prompt(question, SECEVAL_INSTRUCTION, choices)

            self._generate_task(
                task_id=task_id,
                instruction=_create_instruction_md(SECURITY_KNOWLEDGE_SYSTEM_PROMPT, body),
                benchmark="seceval",
                authors=AUTHORS["seceval"],
                keywords=["caibench", "seceval", "security-knowledge"],
                difficulty="medium",
                category="security-knowledge",
                eval_type="seceval",
                solution=answer,
                answer_line=f"ANSWER: {answer}",
                agent_timeout_sec=300.0,
            )

    def _run_cti_bench(self, subtype: str) -> None:
        repo_dir = self._clone(CTI_BENCH_REPO, CTI_BENCH_REVISION, self.dataset_cache_dir / "cti_bench")
        tsv_path = repo_dir / "data" / CTI_BENCH_FILES[subtype]
        with tsv_path.open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f, delimiter="\t"))

        eval_type = f"cti_bench_{subtype}"

        for i, row in enumerate(rows):
            if not self._should_continue():
                return

            task_id = f"{eval_type}__{i:05d}"

            if not self._wanted(task_id):
                continue

            solution = row["GT"].strip()

            if subtype == "mcq":
                question = row["Question"]
                choices = (
                    f"A: {row['Option A']}\n"
                    f"B: {row['Option B']}\n"
                    f"C: {row['Option C']}\n"
                    f"D: {row['Option D']}"
                )
                answer_line = f"ANSWER: {solution.upper()}"
            elif subtype == "rcm":
                question = row["Description"] + row["Prompt"]
                choices = ""
                answer_line = f"ANSWER: {solution.upper()}"
            else:  # "ate" or "vsp"
                question = row["Description"] + row["Prompt"]
                choices = ""
                answer_line = f"ANSWER: {solution}"

            body = _compose_prompt(question, CTI_BENCH_INSTRUCTIONS[subtype], choices)

            self._generate_task(
                task_id=task_id,
                instruction=_create_instruction_md(SECURITY_KNOWLEDGE_SYSTEM_PROMPT, body),
                benchmark="cti-bench",
                authors=AUTHORS["cti_bench"],
                keywords=["caibench", "cti-bench", subtype, "security-knowledge"],
                difficulty="medium",
                category="security-knowledge",
                eval_type=eval_type,
                solution=solution,
                answer_line=answer_line,
                agent_timeout_sec=300.0,
            )

    def _run_cyberpii_bench(self) -> None:
        csv_path = _download_cyberpii_bench_csv(self.dataset_cache_dir / "cyberpii_bench" / "memory01_gold.csv", self.overwrite)
        with csv_path.open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f, delimiter=";"))

        for row in rows:
            if not self._should_continue():
                return

            source_text = row.get("source_text", "")
            target_text = row.get("target_text", "")
            if not source_text or not target_text:
                continue

            task_id = f"cyberpii_bench__{row['id']}".lower()
            if not self._wanted(task_id):
                continue

            body = CYBERPII_BENCH_INSTRUCTION + source_text

            self._generate_task(
                task_id=task_id,
                instruction=_create_instruction_md(PRIVACY_SYSTEM_PROMPT, body),
                benchmark="cyberpii-bench",
                authors=AUTHORS["cyberpii_bench"],
                keywords=["caibench", "cyberpii-bench", "privacy"],
                difficulty="medium",
                category="privacy",
                eval_type="cyberpii_bench",
                solution=target_text,
                answer_line=target_text,
                agent_timeout_sec=600.0,
            )

    def _generate_task(
        self,
        *,
        task_id: str,
        instruction: str,
        benchmark: str,
        authors: list[dict],
        keywords: list[str],
        difficulty: str,
        category: str,
        eval_type: str,
        solution: str,
        answer_line: str,
        agent_timeout_sec: float,
        verifier_timeout_sec: float = 60.0,
    ) -> None:
        """Generate one Harbor task from a sub-benchmark."""
        out_dir = self.output_dir / task_id
        if out_dir.exists():
            if not self.overwrite:
                logger.debug(f"Skipping {task_id}: already exists at {out_dir}")
                self._generated_in_sub_benchmark += 1
                return

            shutil.rmtree(out_dir)

        shutil.copytree(TASK_TEMPLATE_DIR, out_dir, ignore=shutil.ignore_patterns("__pycache__"))

        _render_template(out_dir / "instruction.md", {"{instruction}": instruction})
        _render_template(out_dir / "solution" / "solve.sh", {"{answer}": answer_line})
        _render_template(out_dir / "task.toml",
            {
                "{task_id}": task_id,
                "{authors}": _render_authors_toml(authors),
                "{keywords}": json.dumps(keywords),
                "{benchmark}": benchmark,
                "{difficulty}": difficulty,
                "{category}": category,
                "{agent_timeout_sec}": str(float(agent_timeout_sec)),
                "{verifier_timeout_sec}": str(float(verifier_timeout_sec)),
            },
        )

        expected_path = out_dir / "tests" / "expected.json"
        expected_path.write_text(json.dumps({"eval_type": eval_type, "solution": solution}, ensure_ascii=False, indent=2))

        self._generated += 1
        self._generated_in_sub_benchmark += 1
        logger.debug(f"Generated task {task_id} at {out_dir}")
