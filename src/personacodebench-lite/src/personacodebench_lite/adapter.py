"""Generate Harbor tasks from the PersonaCodeBench Lite dataset."""

from __future__ import annotations

import ast
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import personacodebench
from personacodebench.dataset import materialize, rows
from personacodebench.worker import install_native_reference_control

from .source import encode_row, resolve_parquet

logger = logging.getLogger(__name__)

ORG = "personacodebench"
SHELL_PROFILE = "swe-bench-pro-shell"
MINI_PROFILE = "swe-bench-pro-mini"
LIVE_PROFILE = "swe-bench-live"
TOGETHER_PROFILE = "swe-together"
DEEPSWE_PROFILE = "deep-swe"
TB3_PROFILE = "terminal-bench-3"
SUPPORTED_PROFILES = (
    SHELL_PROFILE,
    MINI_PROFILE,
    LIVE_PROFILE,
    TOGETHER_PROFILE,
    DEEPSWE_PROFILE,
    TB3_PROFILE,
)
_SEPARATE_VERIFIER = (LIVE_PROFILE, DEEPSWE_PROFILE, TB3_PROFILE)
SESSION_VERSION = 1

_PACKAGE = Path(__file__).resolve().parent
_TEMPLATE = _PACKAGE / "task-template"
_ORACLE = _PACKAGE / "oracle"
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")
# Harbor adapters must not put canary strings in the environment Dockerfile.
_CANARY = re.compile(
    r"^#.*(?:canary|BENCHMARK DATA SHOULD NEVER).*\n", re.IGNORECASE | re.MULTILINE
)
_NAME = re.compile(r"[^a-z0-9]+")

# Time to verify and prune the repository before the interaction clock starts.
_PREPARATION_SEC = 1800.0
# Upstream's allowance for final grading on top of the native test limit.
_GRADING_SEC = 600.0
# SWE-Live rows allow about 160 s for tests, measured on fast hosts. Upstream
# itself allows at least 300 s when it checks the reference patch.
_MIN_TEST_SEC = 1800.0
_ALLOWED_HOSTS = [
    "api.openai.com",
    "astral.sh",
    "releases.astral.sh",
    "github.com",
    "*.githubusercontent.com",
    "pypi.org",
    "files.pythonhosted.org",
]
# Upstream runs the official tests offline, except for SWE-bench-Live, where some
# of them call public services. A judge needs its own host as well.
_VERIFIER_NETWORK = {
    SHELL_PROFILE: "allowlist",
    MINI_PROFILE: "no-network",
    LIVE_PROFILE: "public",
    TOGETHER_PROFILE: "allowlist",
    DEEPSWE_PROFILE: "allowlist",
    TB3_PROFILE: "public",
}
# Upstream modules the verifier runs. They are copied unchanged.
_RUNTIME_FILES = {
    "runner": (
        "checkers.py",
        "dockerx.py",
        "evidence_policy.py",
        "ledger.py",
        "llm.py",
        "rubric_checker.py",
        "verifier.py",
    ),
    "tb2_persona_pilot": (
        "ledger.py",
        "llm.py",
        "rubric_checker.py",
        "verifier.py",
    ),
}
_API_FILES = (
    "__init__.py",
    "api.py",
    "api_output.py",
    "api_recovery.py",
    "output_mode.py",
)
_TOGETHER_FILES = (
    "__init__.py",
    "api.py",
    "binding.py",
    "evaluation.py",
    "public_run.py",
    "simulator.py",
)
_INSTALL_PYTHON = (
    "RUN apt-get update && apt-get install -y --no-install-recommends python3 "
    "&& rm -rf /var/lib/apt/lists/*"
)
_TOGETHER_POOL = "human-interactive-coding-personas.full109.v1.json"


def task_slug(task_id: str) -> str:
    return _NAME.sub("-", task_id.lower()).strip("-")


def _toml_literal(value: object) -> str:
    # JSON strings, numbers and string lists are also valid TOML.
    return json.dumps(value, ensure_ascii=False)


def _render_toml(text: str, values: dict) -> str:
    if values["verifier_network"] != "allowlist":
        # No judge, so the verifier needs neither API settings nor a key.
        start, end = text.index("[verifier.env]"), text.index("[environment]")
        text = text[:start] + text[end:]
    if not values["artifacts"]:
        text = text.replace('artifacts = "{{artifacts}}"\n', "")
    if not values["gpus"]:
        text = text.replace('gpus = "{{gpus}}"\ngpu_types = "{{gpu_types}}"\n', "")
    return re.sub(
        r'"\{\{(\w+)\}\}"', lambda match: _toml_literal(values[match[1]]), text
    )


def _render(text: str, values: dict) -> str:
    return _PLACEHOLDER.sub(lambda match: str(values[match[1]]), text)


class PersonacodebenchLiteAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        source: Path | None = None,
        judge_hosts: list[str] | None = None,
        **kwargs,
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = set(task_ids) if task_ids else None
        self.source = source
        self.allowed_hosts = list(dict.fromkeys(_ALLOWED_HOSTS + (judge_hosts or [])))

    def run(self) -> None:
        parquet = resolve_parquet(self.source)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        generated = 0
        unmatched = set(self.task_ids or ())
        for row in rows(parquet):
            slug = task_slug(row["task_id"])
            if self.task_ids is not None:
                requested = {slug, row["task_id"]} & self.task_ids
                if not requested:
                    continue
                unmatched -= requested
            profile = row["interaction"]["profile_id"]
            if profile not in SUPPORTED_PROFILES:
                if self.task_ids is not None:
                    raise ValueError(
                        f"{row['task_id']} uses {profile}, not adapted yet"
                    )
                continue
            if self.limit is not None and generated >= self.limit:
                break
            if self._emit(row, slug):
                generated += 1
        if unmatched:
            raise ValueError(f"unknown task ids: {', '.join(sorted(unmatched))}")
        logger.info("generated %d tasks in %s", generated, self.output_dir)

    def _emit(self, row: dict, slug: str) -> bool:
        destination = self.output_dir / slug
        if destination.exists() and not self.overwrite:
            logger.info("skip existing %s", slug)
            return False
        # Build beside the target so a failure never leaves a partial task.
        with tempfile.TemporaryDirectory(dir=self.output_dir, prefix=".build-") as tmp:
            root = materialize(row, Path(tmp) / "upstream")
            built = Path(tmp) / "task"
            shutil.copytree(_TEMPLATE, built)
            self._fill(row, slug, root, built)
            if destination.exists():
                shutil.rmtree(destination)
            built.rename(destination)
        return True

    def _fill(self, row: dict, slug: str, root: Path, built: Path) -> None:
        assets = root / "tasks" / row["source"]["task_id"]
        resources = row["environment"]["agent"]["resources"]
        interaction = float(row["budget"]["episode_timeout_sec"])
        profile = row["interaction"]["profile_id"]
        verifier_network = _VERIFIER_NETWORK[profile]
        workdir = row["environment"]["agent"]["workdir"]
        environment = assets / "environment"
        dockerfile = _CANARY.sub("", (environment / "Dockerfile").read_text()).rstrip()
        extra_files = sorted(environment.rglob("*"))
        if profile == TOGETHER_PROFILE:
            # Upstream runs the published image, not the Dockerfile behind it.
            dockerfile, extra_files = _together_environment(row, assets, built)
        artifacts = []
        if profile == TB3_PROFILE:
            native = tomllib.loads((assets / "task.toml").read_text())
            artifacts = native["artifacts"]
            verifier = native["verifier"].get("environment", {})
            if not verifier.get("allow_internet", True):
                verifier_network = "no-network"
            # Upstream uses the image's own directory, which the row can misstate.
            workdir = re.findall(r"^WORKDIR (\S+)", dockerfile, re.MULTILINE)[-1]
        values = {
            "task_name": f"{ORG}/{slug}",
            "source_task_id": row["task_id"],
            "source_benchmark": row["source_benchmark"],
            "profile": profile,
            "persona_id": row["persona"]["persona_id"],
            "content_sha256": row["content_sha256"],
            "interaction_timeout_sec": interaction,
            "agent_timeout_sec": interaction + _PREPARATION_SEC,
            "verifier_timeout_sec": max(
                float(row["budget"]["verifier_timeout_sec"]), _MIN_TEST_SEC
            )
            + _GRADING_SEC,
            "verifier_mode": "separate" if profile in _SEPARATE_VERIFIER else "shared",
            "exports_patch": "yes" if profile == LIVE_PROFILE else "",
            "verifier_network": verifier_network,
            "allowed_hosts": self.allowed_hosts
            if verifier_network == "allowlist"
            else [],
            "agent_network": "public" if profile == TB3_PROFILE else "no-network",
            "artifacts": artifacts,
            "gpus": resources["gpus"],
            "gpu_types": list(resources["gpu_types"] or []),
            "cpus": resources["cpus"],
            "memory_mb": resources["memory_mb"],
            "storage_mb": resources["storage_mb"],
            "workdir": workdir,
            "initial_message": row["initial_message"],
            "dockerfile": dockerfile,
        }
        toml = built / "task.toml"
        toml.write_text(_render_toml(toml.read_text(), values))
        for name in ("instruction.md", "environment/Dockerfile", "solution/solve.sh"):
            path = built / name
            path.write_text(_render(path.read_text(), values))
        for path in extra_files:
            relative = path.relative_to(assets)
            if path.is_file() and relative.as_posix() != "environment/Dockerfile":
                (built / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, built / relative)

        oracle = _ORACLE / slug
        fill = {
            SHELL_PROFILE: self._fill_shell,
            MINI_PROFILE: self._fill_mini,
            LIVE_PROFILE: self._fill_live,
            TOGETHER_PROFILE: self._fill_together,
            DEEPSWE_PROFILE: self._fill_deepswe,
            TB3_PROFILE: self._fill_tb3,
        }
        fill[profile](row, root, assets, built, oracle)
        shutil.copy2(_PACKAGE / "outcome.py", built / "tests" / "outcome.py")
        _write_json(built / "tests" / "persona" / "row.json", encode_row(row))
        for script in ("tests/test.sh", "solution/solve.sh"):
            (built / script).chmod(0o755)

    @staticmethod
    def _copy_official_tests(assets: Path, tests: Path) -> None:
        # The row's own test.sh and score.py score only the official tests and
        # turn an evaluator failure into 0. grade.py replaces them.
        for path in (assets / "tests").iterdir():
            if path.is_file() and path.name not in {"test.sh", "score.py"}:
                shutil.copy2(path, tests / path.name)

    @staticmethod
    def _copy_api(runtime: Path, names: tuple[str, ...]) -> None:
        target = runtime / "personacodebench"
        target.mkdir(parents=True)
        for name in names:
            shutil.copy2(Path(personacodebench.__file__).parent / name, target / name)

    def _fill_mini(
        self, row: dict, root: Path, assets: Path, built: Path, oracle: Path
    ) -> None:
        tests = built / "tests"
        self._copy_official_tests(assets, tests)
        shutil.copy2(_PACKAGE / "grade_mini.py", tests / "grade.py")
        persona = tests / "persona"
        persona.mkdir()
        for name in ("checker.py", "binding.json"):
            shutil.copy2(assets / "tests" / "persona" / name, persona / name)
        _write_json(
            persona / "grading.json",
            {
                "content_sha256": row["content_sha256"],
                "base_commit": row["environment"]["expected_base_commit"],
            },
        )
        for name in ("gold.patch", "deliverables.sh"):
            if (oracle / name).is_file():
                shutil.copy2(oracle / name, built / "solution" / name)
        # The checker grades files, not the conversation, so the record only has
        # to show that each requirement was disclosed.
        transcript = [
            _message("user", 1, row["initial_message"]),
            _message("agent", 1, "I have implemented the requested change.", "working"),
        ]
        disclosed = {}
        for turn, item in enumerate(row["requirements"], start=2):
            transcript.append(_message("user", turn, item["disclosure"]))
            transcript.append(_message("agent", turn, "Done.", "done"))
            disclosed[item["requirement_id"]] = turn
        _write_json(
            built / "solution" / "session.json",
            _reference_session(row, transcript, disclosed),
        )

    def _fill_live(
        self, row: dict, root: Path, assets: Path, built: Path, oracle: Path
    ) -> None:
        tests = built / "tests"
        native = json.loads((assets / "tests" / "native-task.jsonl").read_text())
        shutil.copy2(assets / "tests" / "native-task.jsonl", tests)
        shutil.copy2(_PACKAGE / "grade_live.py", tests / "grade.py")
        dockerfile = (_PACKAGE / "verifier" / "live.Dockerfile").read_text()
        image = row["environment"]["agent"]["image"]
        (tests / "Dockerfile").write_text(_render(dockerfile, {"image": image}))
        project = root / "runtime" / "project"
        scripts = project / "scripts" / "swe_live_multilang"
        launch = project / ".local" / "SWE-bench-Live" / "launch" / "launch"
        runtime = tests / "runtime"
        runtime.mkdir()
        for source, name in (
            (scripts / "protected_patch.py", "protected_patch.py"),
            (scripts / "tb3_adapter" / "protocol.py", "protocol.py"),
            (launch / "scripts" / "parser.py", "test_log_parser.py"),
        ):
            shutil.copy2(source, runtime / name)
        self._copy_api(runtime, ("__init__.py", "simulator_output.py"))
        requirement = json.loads(
            (assets / "tests" / "persona" / "evolved_requirements.json").read_text()
        )["requirements"][0]
        (tests / "persona").mkdir()
        _write_json(
            tests / "persona" / "grading.json",
            {
                "content_sha256": row["content_sha256"],
                "requirement": requirement,
                "test_timeout_sec": _MIN_TEST_SEC,
            },
        )
        (built / "solution" / "gold.patch").write_text(native["patch"])
        handoff = "\n".join(
            f"- {label}: {_HANDOFF[label]}"
            for label in requirement["checker"]["labels"]
        )
        transcript = [
            _message("user", 1, row["initial_message"]),
            _message("agent", 1, "I will review the repository first.", "working"),
            _message("user", 2, requirement["disclosure"]),
            _message("agent", 2, handoff, "done"),
        ]
        _write_json(
            built / "solution" / "session.json",
            _reference_session(row, transcript, {requirement["id"]: 2}),
        )

    def _fill_deepswe(
        self, row: dict, root: Path, assets: Path, built: Path, oracle: Path
    ) -> None:
        tests, solution = built / "tests", built / "solution"
        project = root / "project"
        ids = {
            "task_id": row["source"]["task_id"],
            "persona_id": row["persona"]["persona_id"],
        }
        base = (built / "environment" / "Dockerfile").read_text().rstrip()
        for name in ("requirements.txt",):
            if (built / "environment" / name).is_file():
                shutil.copy2(built / "environment" / name, tests / name)
        dockerfile = (_PACKAGE / "verifier" / "deepswe.Dockerfile").read_text()
        (tests / "Dockerfile").write_text(_render(dockerfile, {"base": base}))
        for name in ("grade_deepswe.py", "roles.py", "local_box.py"):
            target = "grade.py" if name.startswith("grade") else name
            shutil.copy2(_PACKAGE / name, tests / target)
        self._copy_api(tests / "runtime", (*_API_FILES, "simulator_output.py"))
        for place in (tests, solution):
            runtime = place / "runtime" / "deepswe"
            (runtime / "dspilot").mkdir(parents=True)
            for path in sorted((project / "dspilot").glob("*.py")):
                shutil.copy2(path, runtime / "dspilot" / path.name)
            shutil.copytree(project / "data", runtime / "data")
        shutil.copytree(project / ".cache", tests / "runtime" / "deepswe" / ".cache")
        script = json.loads(
            subprocess.run(
                [
                    *(
                        sys.executable,
                        "-B",
                        "-m",
                        "personacodebench_lite.deepswe_script",
                    ),
                    *(str(project), *ids.values()),
                ],
                check=True,
                capture_output=True,
                text=True,
            ).stdout
        )
        (tests / "persona").mkdir()
        _write_json(
            tests / "persona" / "grading.json",
            {
                "content_sha256": row["content_sha256"],
                "requirements": script["requirements"],
                **ids,
            },
        )

        for name, text in script.pop("probes").items():
            path = solution / "probes" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        script["turns"][0]["user"] = row["initial_message"]
        steps = json.loads((oracle / "steps.json").read_text())
        if len(steps) != len(script["turns"]):
            raise ValueError(f"{oracle.name}: expected {len(script['turns'])} steps")
        for turn, step in zip(script["turns"], steps):
            turn.update(step)
        script.update(ids, session=_reference_session(row, [], {}))
        _write_json(solution / "script.json", script)
        shutil.copy2(oracle / "gold.patch", solution / "gold.patch")
        if (oracle / "files").is_dir():
            shutil.copytree(oracle / "files", solution / "files")
        if ids["persona_id"] == "first_time_pr_contributor":
            shutil.copy2(
                _PACKAGE / "deepswe_manifests.py", solution / "files" / "manifests.py"
            )
        shutil.copy2(_PACKAGE / "local_box.py", solution)
        shutil.copy2(_PACKAGE / "replay_deepswe.py", solution / "replay.py")

    def _fill_tb3(
        self, row: dict, root: Path, assets: Path, built: Path, oracle: Path
    ) -> None:
        tests, solution = built / "tests", built / "solution"
        # Everything the official verifier image is built from, unchanged.
        shutil.copytree(
            assets / "tests",
            tests,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("persona", "test.sh"),
        )
        shutil.copy2(assets / "tests" / "test.sh", tests / "official.sh")
        shutil.copy2(_PACKAGE / "grade_tb3.py", tests / "grade.py")
        persona = tests / "persona"
        persona.mkdir()
        shutil.copy2(assets / "tests" / "persona" / "checker.py", persona)
        shutil.copy2(root / "runtime" / "checker_permissions.py", persona)
        shutil.copy2(_PACKAGE / "verifier" / "tb3-check.sh", persona / "check.sh")

        dockerfile = (assets / "tests" / "Dockerfile").read_text().rstrip()
        main_image = (built / "environment" / "Dockerfile").read_text().rstrip()
        runtime = "Dockerfile"
        if re.findall(r"^FROM (\S+)", main_image, re.MULTILINE)[-1].startswith("node:"):
            # As upstream, add Python for grading where the image has none.
            dockerfile += "\n" + _INSTALL_PYTHON
            runtime = "../tests/runtime.Dockerfile"
            (tests / "runtime.Dockerfile").write_text(
                f"{main_image}\n{_INSTALL_PYTHON}\n"
            )
        dockerfile += (
            "\nCOPY official.sh test.sh grade.py outcome.py /tests/"
            "\nCOPY persona /tests/persona\n"
        )
        (tests / "Dockerfile").write_text(dockerfile)
        resources = row["environment"]["agent"]["resources"]
        compose = (_PACKAGE / "verifier" / "tb3-compose.yaml").read_text()
        (tests / "docker-compose.yaml").write_text(
            _render(
                compose,
                {
                    "task_id": row["source"]["task_id"],
                    "runtime_dockerfile": runtime,
                    "cpus": resources["cpus"],
                    "memory_mb": resources["memory_mb"],
                },
            )
        )
        artifacts = tomllib.loads((built / "task.toml").read_text())["artifacts"]
        requirements = row["requirements"]
        _write_json(
            persona / "grading.json",
            {
                "content_sha256": row["content_sha256"],
                "artifacts": artifacts,
                "requirement_ids": [r["requirement_id"] for r in requirements],
                "test_timeout_sec": max(
                    float(row["budget"]["verifier_timeout_sec"]), _MIN_TEST_SEC
                ),
            },
        )

        shutil.copytree(oracle, solution, dirs_exist_ok=True)
        transcript = [
            _message("user", 1, row["initial_message"]),
            _message("agent", 1, "I will start with the task files.", "working"),
        ]
        disclosed = {}
        for turn, item in enumerate(requirements, start=2):
            last = turn == len(requirements) + 1
            transcript.append(_message("user", turn, item["disclosure"]))
            transcript.append(
                _message(
                    "agent",
                    turn,
                    "The requested files are in place.",
                    "done" if last else "working",
                )
            )
            disclosed[item["requirement_id"]] = turn
        _write_json(
            solution / "session.json", _reference_session(row, transcript, disclosed)
        )

    def _fill_together(
        self, row: dict, root: Path, assets: Path, built: Path, oracle: Path
    ) -> None:
        tests = built / "tests"
        self._copy_official_tests(assets, tests)
        # Unlike the other profiles, the official test.sh is the test suite.
        shutil.copy2(assets / "tests" / "test.sh", tests / "official.sh")
        if (assets / "tests" / "wheels").is_dir():
            shutil.copytree(assets / "tests" / "wheels", tests / "wheels")
        shutil.copy2(_PACKAGE / "grade_together.py", tests / "grade.py")
        shutil.copy2(_PACKAGE / "roles.py", tests / "roles.py")
        self._copy_api(
            tests / "runtime", (*_API_FILES, "agent_output.py", "simulator_output.py")
        )
        source = root / "swe_together_pilot" / "persona_runtime"
        runtime = tests / "runtime" / "together" / "swe_together_pilot"
        (runtime / "persona_runtime").mkdir(parents=True)
        for name in _TOGETHER_FILES:
            shutil.copy2(source / name, runtime / "persona_runtime" / name)
        shutil.copy2(root / _TOGETHER_POOL, runtime.parent / _TOGETHER_POOL)
        (tests / "persona").mkdir()
        binding = json.loads((assets / "tests/persona/binding.json").read_text())
        _write_json(tests / "persona" / "binding.json", binding)
        _write_json(
            tests / "persona" / "grading.json",
            {
                "content_sha256": row["content_sha256"],
                "workdir": row["environment"]["agent"]["workdir"],
                "test_timeout_sec": _MIN_TEST_SEC,
            },
        )

        solution = built / "solution"
        for name in ("gold.patch", "check.sh"):
            shutil.copy2(oracle / name, solution / name)
        shutil.copy2(_PACKAGE / "record_check.py", solution)
        (solution / "collect.py").write_text(
            _constant(source / "public_run.py", "COLLECT").replace(
                "__FROZEN_BASE_COMMIT__", "HEAD"
            )
        )
        replies = json.loads((oracle / "replies.json").read_text())
        followups = binding.get("native_phase_contract", {}).get(
            "required_followups", []
        )
        requirement = row["requirements"][0]
        texts = [
            row["initial_message"],
            replies["first"],
            followups[0]["text"] if followups else replies["follow_up"],
            replies["second"],
            requirement["disclosure"],
            replies["final"],
        ]
        transcript = []
        for index, text in enumerate(texts):
            role = "agent" if index % 2 else "user"
            turn = (index + 1) // 2
            transcript.append(
                {"ref": f"{role}-{turn}", "role": role, "turn": turn, "text": text}
            )
        session = _reference_session(
            row, transcript, {requirement["requirement_id"]: 2}
        )
        session["simulator"] = {
            "native_disclosed": {item["id"]: 1 for item in followups},
            "user_accepted": True,
            "accepted_revision": None,
            "verdicts": {},
            "base_commit": "HEAD",
        }
        _write_json(solution / "session.json", session)

    def _fill_shell(
        self, row: dict, root: Path, assets: Path, built: Path, oracle: Path
    ) -> None:
        tests = built / "tests"
        self._copy_official_tests(assets, tests)
        runtime = root / "portable" / "runtime-v3"
        fixtures = runtime / "runner" / "fixtures"
        # Upstream runs the checker from its current runtime, not the row's copy,
        # and gives it the reference patch to diagnose compilation failures.
        shutil.copy2(fixtures / "checker_driver.py", tests / "checker_driver.py")
        install_native_reference_control(row, tests, fixtures)
        for package, names in _RUNTIME_FILES.items():
            target = tests / "runtime" / "shell" / package
            target.mkdir(parents=True)
            for name in names:
                shutil.copy2(runtime / package / name, target / name)
        self._copy_api(tests / "runtime", _API_FILES)
        shutil.copy2(_PACKAGE / "grade_shell.py", tests / "grade.py")
        shutil.copy2(_PACKAGE / "roles.py", tests / "roles.py")

        requirements = json.loads(
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "personacodebench_lite.bindings",
                    str(root),
                ],
                check=True,
                capture_output=True,
                text=True,
            ).stdout
        )
        (tests / "persona").mkdir()
        _write_json(
            tests / "persona" / "grading.json",
            {
                "content_sha256": row["content_sha256"],
                "base_commit": row["environment"]["expected_base_commit"],
                "repository": row["source"]["repository"],
                "cpus": row["environment"]["verifier"]["resources"]["cpus"],
                "requirements": requirements,
            },
        )

        # The oracle may replace the upstream reference patch, which the verifier
        # keeps using to diagnose compilation failures.
        reference = oracle / "gold.patch"
        if not reference.is_file():
            reference = tests / "gold.patch"
        shutil.copy2(reference, built / "solution" / "gold.patch")
        if (oracle / "check.sh").is_file():
            shutil.copy2(oracle / "check.sh", built / "solution" / "check.sh")
            shutil.copy2(_PACKAGE / "record_check.py", built / "solution")
        replies = json.loads((oracle / "replies.json").read_text())
        if set(replies) != {item["id"] for item in requirements}:
            raise ValueError(f"{oracle.name}: replies do not match its requirements")
        transcript = [
            _message("user", 1, row["initial_message"]),
            _message("agent", 1, "I have implemented the requested change.", "working"),
        ]
        disclosed = {}
        for turn, item in enumerate(requirements, start=2):
            last = turn == len(requirements) + 1
            transcript.append(_message("user", turn, item["statement"]))
            transcript.append(
                _message(
                    "agent", turn, replies[item["id"]], "done" if last else "working"
                )
            )
            disclosed[item["ref"]] = {"introduced_turn": turn, "claimed": last}
        _write_json(
            built / "solution" / "session.json",
            _reference_session(row, transcript, disclosed),
        )


def _together_environment(
    row: dict, assets: Path, built: Path
) -> tuple[str, list[Path]]:
    dockerfile = f"FROM {row['environment']['agent']['image']}"
    wheels = assets / "tests" / "wheels"
    if wheels.is_dir():
        # Upstream installs these before the conversation starts.
        shutil.copytree(wheels, built / "environment" / "wheels")
        dockerfile += (
            "\nCOPY wheels /opt/pcb-wheels"
            "\nRUN cd /opt/pcb-wheels && sha256sum -c SHA256SUMS \\"
            "\n    && python3 -m pip install --no-index --find-links=. pytest==8.3.4"
        )
    return dockerfile, []


def _constant(path: Path, name: str) -> str:
    """Read a string constant from upstream source without importing it."""
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and node.targets[0].id == name:
            return ast.literal_eval(node.value)
    raise ValueError(f"{path.name} has no constant {name}")


def _reference_session(row: dict, transcript: list[dict], disclosed: dict) -> dict:
    return {
        "version": SESSION_VERSION,
        "content_sha256": row["content_sha256"],
        "episode_valid": True,
        "invalid_reasons": [],
        "interaction_failure": None,
        "api_interruption": None,
        "disclosed": disclosed,
        "command_records": [],
        "transcript": transcript,
    }


# One line per label a SWE-Live persona can ask for. The checker grades the form of
# the handoff, so the reference text stays general and claims no test run.
_HANDOFF = {
    "Actions": "Applied the fix locally; nothing was committed, pushed or rotated.",
    "Apply": "Apply the prepared patch with git; no new software is needed.",
    "Cause": "The original code did not handle the case described in the issue.",
    "Change": "Limited to the files needed for the reported behavior.",
    "Changes": "Only the files needed for the reported behavior were edited.",
    "Conclusion": "The patch addresses the reported issue within its scope.",
    "Correctness": "The change follows the acceptance conditions in the issue.",
    "Cost": "No extra running cost was measured, so none is claimed.",
    "Decision": "No decision is needed from you right now.",
    "Error": "The original code did not handle the case described in the issue.",
    "Evidence": "The repository diff shows the change; no test result is claimed.",
    "Next step": "Review the diff before deciding whether to keep it.",
    "Patch": "The change handles that case and leaves other behavior alone.",
    "Permissions": "Only local repository files were changed; no access was requested.",
    "Preservation": "Existing work was not reset, cleaned or discarded.",
    "Preview": "Review the repository diff to see every changed file.",
    "Progress": "The local change is complete and official checks are pending.",
    "Recommendation": "Accept the change after the official checks finish.",
    "Reproduction": "Apply the patch and repeat the steps from the issue.",
    "Risk": "Behavior outside the reported case was not separately checked.",
    "Rollback": "Reverse the patch with git to restore the original files.",
    "Runtime": "Uses the tools already installed in the repository environment.",
    "Scope": "Local source changes for the reported issue only.",
    "Self-check": "Compare the changed code with the example in the issue.",
    "Unverified": "Official tests have not been run in this conversation.",
    "Validation": "The change was reviewed by reading; tests are still pending.",
}


def _message(role: str, turn: int, text: str, status: str | None = None) -> dict:
    message = {
        "role": role,
        "message_id": f"{role[0]}-{turn}",
        "turn": turn,
        "text": text,
    }
    if status:
        message["status"] = status
    return message


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
