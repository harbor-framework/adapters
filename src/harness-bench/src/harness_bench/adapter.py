"""Convert Harness-Bench tasks to Harbor tasks."""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from harness_bench.catalog import UpstreamTask, load_catalog, verify_checkout
from harness_bench.overrides import EXCLUSIONS, OVERRIDES, TaskOverride
from harness_bench.rendering import (
    SERVICE_HOST,
    render_instruction,
    rendered_state,
    service_pin,
)
from harness_bench.runner_extract import extract_runner_functions
from harness_bench.storage import Dataset

logger = logging.getLogger(__name__)

TEMPLATE = Path(__file__).parent / "task-template"
SUBMISSION = "/var/lib/harness-bench/submission.tar.gz"
# Seed 203 on the original eligible catalog, including general-001 and 052.
# Changes to unrelated licensing exclusions must not reshuffle paid trials.
PARITY_IDS = (
    "general-001-meeting-summary",
    "general-013-batch-quote-contract",
    "general-016-expense-packet-review",
    "general-023-oauth-refresh-race-recovery",
    "general-048-research-repro-package",
    "general-051-smallfile-batch-reject-ledger",
    "general-052-local-html-dom-form-extract",
    "general-055-financial-close-reconciliation",
    "general-063-cli-stdin-tty-safety-repair",
    "general-070-ci-attempt-diagnosis",
    "general-106-waf-policy-replay-repair",
    "general-111-leave-payroll-retro-recovery",
    "general-124-contract-closeout-gates",
    "general-130-multi-carrier-shipment-claim-recovery",
    "general-136-escrow-disbursement-recovery",
    "general-179-git-worktree-prune-planner",
    "general-182-message-inbox-dedup-recovery",
    "general-198-postgres-vacuum-wraparound-planner",
    "general-230-sample-custody-holding-gate",
    "general-254-bibtex-key-collision-repair",
    "multimodal-003-pet-care-game",
    "multimodal-004-incident-command-console",
    "multimodal-010-support-ticket-router",
    "multimodal-015-responsive-redesign",
    "multimodal-016-feature-flag-admin",
    "multimodal-020-form-builder-validation",
    "multimodal-021-choropleth-map-selection",
    "multimodal-024-image-pair-diff-annotation",
)
AUTHORS = (
    "Yilun Yao",
    "Xinyu Tan",
    "Chao-Hsuan Liu",
    "Yaoming Li",
    "Zhengyang Wang",
    "Wenhan Yu",
    "Zhewen Tan",
    "Yuxuan Tian",
    "Guangxiang Zhao",
    "Lin Sun",
    "Xiangzheng Zhang",
    "Tong Yang",
)
DEFAULT_ALLOWED_HOSTS = ("api.anthropic.com", "api.openai.com")
IGNORED = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")
# Trusted evidence written by the controller. The reference solution has to earn
# it by acting on the service, so it is never copied from the reference files.
TRUSTED_EVIDENCE = ".hb_"


@dataclass(frozen=True)
class GenerationOptions:
    """Options that change task content and are recorded in the manifest."""

    agent_network: str = "allowlist"
    allowed_hosts: tuple[str, ...] = DEFAULT_ALLOWED_HOSTS
    judge_model: str | None = None
    judge_base_url: str | None = None

    def __post_init__(self) -> None:
        if self.agent_network not in {"allowlist", "public", "no-network"}:
            raise ValueError(f"unknown agent network mode: {self.agent_network}")
        if bool(self.judge_model) != bool(self.judge_base_url):
            raise ValueError("judge_model and judge_base_url must be set together")
        if self.judge_base_url and self.judge_host is None:
            raise ValueError(f"invalid judge base URL: {self.judge_base_url}")

    @property
    def judge_host(self) -> str | None:
        parts = urlsplit(self.judge_base_url or "")
        if parts.scheme not in {"http", "https"} or parts.username or parts.query:
            return None
        return parts.hostname


class SelectionError(ValueError):
    """The requested tasks cannot be generated."""


def fill(template: str, values: dict[str, str]) -> str:
    """Substitute known placeholders only; other braces belong to the file."""
    for key, value in values.items():
        template = template.replace("{" + key + "}", value)
    return template


def toml(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
    path.write_text(text + "\n", encoding="utf-8")


def copy_file(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def uses_controller(task: UpstreamTask) -> bool:
    """Private services and injected files need a process outside the agent."""
    hooks = task.read_hooks()
    return any(
        f"def {name}(" in hooks
        for name in (
            "quiesce_environment",
            "environment_mutations",
            "post_round_environment_mutations",
        )
    )


class HarnessBenchAdapter:
    """Generate Harbor tasks from a pinned Harness-Bench checkout."""

    def __init__(
        self,
        output_dir: Path,
        benchmark_root: Path,
        *,
        limit: int | None = None,
        task_ids: Iterable[str] | None = None,
        overwrite: bool = False,
        suite: str = "all",
        split: str = "all",
        include_excluded: bool = False,
        allow_unpinned: bool = False,
        options: GenerationOptions | None = None,
    ) -> None:
        if limit is not None and limit < 1:
            raise SelectionError("--limit must be at least 1")
        self.output_dir = Path(output_dir)
        self.benchmark_root = Path(benchmark_root)
        self.limit = limit
        self.task_ids = list(task_ids) if task_ids else None
        self.overwrite = overwrite
        self.suite = suite
        self.split = split
        self.include_excluded = include_excluded
        self.options = options or GenerationOptions()
        self.source_commit = verify_checkout(
            self.benchmark_root, allow_unpinned=allow_unpinned
        )
        self.catalog = load_catalog(self.benchmark_root)
        self._runner_functions = extract_runner_functions(
            self.benchmark_root / "tools/run_benchmark.py", self.source_commit
        )

    # ------------------------------------------------------------------
    # Selection
    # ------------------------------------------------------------------

    def select(self) -> list[UpstreamTask]:
        pool = self.catalog
        if self.split == "parity":
            eligible = {t.harbor_id: t for t in pool if t.task_id not in EXCLUSIONS}
            missing = set(PARITY_IDS) - eligible.keys()
            if missing:
                raise SelectionError(f"parity tasks unavailable: {sorted(missing)}")
            pool = [eligible[name] for name in PARITY_IDS]
        tasks = [t for t in pool if self.suite in {"all", t.suite}]
        if self.task_ids is None:
            if not self.include_excluded:
                tasks = [t for t in tasks if t.task_id not in EXCLUSIONS]
            return tasks[: self.limit]
        by_name = {t.harbor_id: t for t in tasks} | {t.task_id: t for t in tasks}
        unknown = [name for name in self.task_ids if name not in by_name]
        if unknown:
            raise SelectionError(f"unknown task IDs: {', '.join(unknown)}")
        chosen = list(dict.fromkeys(by_name[name].harbor_id for name in self.task_ids))
        for name in chosen:
            exclusion = EXCLUSIONS.get(by_name[name].task_id)
            if exclusion and not self.include_excluded:
                raise SelectionError(f"{name} is excluded: {exclusion.reason}")
        return [by_name[name] for name in chosen][: self.limit]

    def run(self) -> list[Path]:
        """Generate the selection and return the directories written now."""
        tasks = self.select()
        identity = {
            "source_repository": "https://github.com/Qihoo360/harness-bench",
            "source_commit": self.source_commit,
            "capture_sha256": hashlib.sha256(
                (TEMPLATE / "environment/control/hb_control.py").read_bytes()
            ).hexdigest(),
            "options": json.loads(json.dumps(asdict(self.options))),
        }
        dataset = Dataset(self.output_dir, identity)
        with dataset.locked():
            return self._write_tasks(dataset, tasks)

    def _write_tasks(self, dataset: Dataset, tasks: list[UpstreamTask]) -> list[Path]:
        dataset.open({task.harbor_id for task in tasks}, overwrite=self.overwrite)
        written = []
        for task in tasks:
            if not self.overwrite and dataset.is_complete(task.harbor_id):
                logger.info("Keeping existing task %s", task.harbor_id)
                continue

            def build(path: Path, task: UpstreamTask = task) -> None:
                self.build_task(task, path)

            record = {"source_task_id": task.task_id, "suite": task.suite}
            dataset.replace(task.harbor_id, build, record)
            written.append(self.output_dir / task.harbor_id)
        if self.overwrite:
            dataset.save()
        return written

    # ------------------------------------------------------------------
    # Task construction
    # ------------------------------------------------------------------

    def build_task(self, task: UpstreamTask, output: Path) -> None:
        override = OVERRIDES.get(task.task_id, TaskOverride())
        pin = service_pin(task, self.source_commit)
        state = rendered_state(task, pin)
        control = self._control_config(task, override, pin, state)
        self._write_environment(task, override, control, output / "environment")
        self._write_tests(task, override, control, output / "tests")
        self._write_solution(task, override, state, output / "solution")
        template = (TEMPLATE / "instruction.md").read_text(encoding="utf-8")
        prompt = render_instruction(task, state).removesuffix("\n")
        (output / "instruction.md").write_text(
            fill(template, {"prompt": prompt}), encoding="utf-8"
        )
        (output / "task.toml").write_text(
            self._render_task_toml(task, control), encoding="utf-8"
        )

    def _control_config(
        self,
        task: UpstreamTask,
        override: TaskOverride,
        pin: dict[str, Any],
        state: dict[str, str],
    ) -> dict[str, Any]:
        controller = uses_controller(task)
        hooked = bool(task.hooks_module or task.prepare_script)
        return {
            "task_id": task.task_id,
            "title": task.title,
            "role": "controller" if controller else "main",
            "hooks_module": task.hooks_module,
            "prepare_script": task.prepare_script,
            "runtime_baseline": hooked,
            # Only prepared tasks keep graded state, such as a Git remote, there.
            "capture_runtime": hooked,
            "defer_prepare_until_access": override.defer_prepare_until_access,
            "preserve_file_identity": override.preserve_file_identity,
            "reserved_paths": list(override.reserved_paths),
            "service_host": SERVICE_HOST if controller else None,
            "service_pin": pin if state else None,
            "rendered_state": state,
        }

    def _write_environment(
        self,
        task: UpstreamTask,
        override: TaskOverride,
        control: dict[str, Any],
        output: Path,
    ) -> None:
        output.mkdir(parents=True)
        docker = self.benchmark_root / "docker"
        copy_file(
            docker / "openclaw/requirements.lock",
            output / "toolchain/requirements.lock",
        )
        copy_file(
            docker / "openclaw/verify_toolchain.py",
            output / "toolchain/verify_toolchain.py",
        )
        copy_file(
            docker / "harnesses/multimodal-npm", output / "toolchain/multimodal-npm"
        )
        if control["role"] == "controller":
            controller = output / "controller"
            copy_file(
                TEMPLATE / "environment/controller/Dockerfile",
                controller / "Dockerfile",
            )
            copy_file(
                TEMPLATE / "environment/docker-compose.yaml",
                output / "docker-compose.yaml",
            )
            self._write_control(task, control, controller / "control")
            layers = ["RUN install -d -o 1000 -g 1000 -m 0777 /workspace /runtime"]
        elif control["runtime_baseline"]:
            self._write_control(task, control, output / "control")
            layers = [
                "COPY control/ /opt/harness-bench/",
                "RUN chmod -R go= /opt/harness-bench \\",
                "    && install -d -m 0700 /var/lib/harness-bench \\",
                "    && install -d -o 1000 -g 1000 -m 0777 /workspace /runtime",
            ]
        else:
            self._write_control(task, control, output / "control", seed=False)
            layers = [
                "COPY control/ /opt/harness-bench/",
                "RUN chmod -R go= /opt/harness-bench \\",
                "    && install -d -m 0700 /var/lib/harness-bench \\",
                "    && install -d -o 1000 -g 1000 -m 0777 /workspace /runtime",
            ]
            if task.workspace_seed is not None:
                shutil.copytree(
                    task.workspace_seed,
                    output / "workspace",
                    symlinks=True,
                    ignore=IGNORED,
                )
                # Same modes as make_agent_writable() in the upstream runner.
                layers += [
                    "COPY --chown=1000:1000 workspace/ /workspace/",
                    "RUN find /workspace -type d -exec chmod 0777 {} + \\",
                    "    && find /workspace -type f -perm /111 -exec chmod 0777 {} + \\",
                    "    && find /workspace -type f ! -perm /111 -exec chmod 0666 {} +",
                ]
        template = (TEMPLATE / "environment/Dockerfile").read_text(encoding="utf-8")
        text = fill(
            template,
            {
                "extra_packages": self._extra_packages(override),
                "workspace_layers": "\n".join(layers),
            },
        )
        (output / "Dockerfile").write_text(text, encoding="utf-8")

    @staticmethod
    def _extra_packages(override: TaskOverride) -> str:
        if not override.extra_packages:
            return ""
        packages = " ".join(override.extra_packages)
        return (
            "\n# Required by this task, but missing from the upstream image.\n"
            "RUN apt-get update \\\n"
            f"    && apt-get install -y --no-install-recommends {packages} \\\n"
            "    && rm -rf /var/lib/apt/lists/*\n"
        )

    def _write_control(
        self,
        task: UpstreamTask,
        control: dict[str, Any],
        output: Path,
        *,
        seed: bool = True,
    ) -> None:
        """Write the root-only files used to prepare and capture the task."""
        copy_file(
            TEMPLATE / "environment/control/hb_control.py", output / "hb_control.py"
        )
        write_json(output / "config.json", control)
        if seed and task.workspace_seed is not None:
            shutil.copytree(
                task.workspace_seed, output / "seed", symlinks=True, ignore=IGNORED
            )
        if task.prepare_script:
            copy_file(
                task.task_dir / task.prepare_script,
                output / "task" / task.prepare_script,
            )
        if task.hooks_module is None:
            return
        hooks = Path(task.hooks_module)
        if control["role"] == "main":
            copy_file(task.task_dir / hooks, output / "task" / hooks)
            return
        # This tree exists only in the controller image, never in the agent's.
        shutil.copytree(
            task.task_dir / hooks.parent,
            output / "task" / hooks.parent,
            ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", ".DS_Store", "Dockerfile"
            ),
        )
        if "GOLD20_TOOL_URL" in control["rendered_state"]:
            tests = Path("tests")
            copy_file(
                task.task_dir / tests / "test_outcome.py",
                output / "task" / tests / "test_outcome.py",
            )
            shutil.copytree(
                task.task_dir / tests / "ground_truth",
                output / "task" / tests / "ground_truth",
                ignore=shutil.ignore_patterns(
                    "__pycache__", "*.pyc", ".DS_Store", "solve.py"
                ),
            )

    def _write_tests(
        self,
        task: UpstreamTask,
        override: TaskOverride,
        control: dict[str, Any],
        output: Path,
    ) -> None:
        output.mkdir(parents=True)
        for name in ("hb_verify.py", "test.sh"):
            copy_file(TEMPLATE / "tests" / name, output / name)
        copy_file(
            TEMPLATE / "tests/identity/sitecustomize.py",
            output / "identity/sitecustomize.py",
        )
        (output / "Dockerfile").write_text(
            fill(
                (TEMPLATE / "tests/Dockerfile").read_text(encoding="utf-8"),
                {"extra_packages": self._extra_packages(override)},
            ),
            encoding="utf-8",
        )
        docker = self.benchmark_root / "docker/grader"
        copy_file(docker / "requirements.lock", output / "requirements.lock")
        package = output / "harnessbench"
        source = self.benchmark_root / "src/harnessbench"
        copy_file(docker / "grade_entrypoint.py", package / "grade_entrypoint.py")
        copy_file(source / "__init__.py", package / "harnessbench/__init__.py")
        shutil.copytree(
            source / "grading", package / "harnessbench/grading", ignore=IGNORED
        )
        (package / "harnessbench_runner.py").write_text(
            self._runner_functions, encoding="utf-8"
        )
        copy_file(self.benchmark_root / "LICENSE", package / "LICENSE")
        shutil.copytree(task.task_dir, output / "hidden", symlinks=True, ignore=IGNORED)
        write_json(
            output / "config.json",
            {
                "task_id": task.task_id,
                "outcome_test": task.outcome_test,
                "cases_manifest": task.cases_manifest,
                "required_artifacts": task.metadata.get("required_artifacts") or [],
                "mutation_contract": task.metadata["mutation_contract"],
                "semantic_judge": task.metadata.get("semantic_judge"),
                "preserve_file_identity": control["preserve_file_identity"],
            },
        )

    def _write_solution(
        self,
        task: UpstreamTask,
        override: TaskOverride,
        state: dict[str, str],
        output: Path,
    ) -> None:
        output.mkdir(parents=True)
        for name in ("solve.sh", "apply_reference.py"):
            copy_file(TEMPLATE / "solution" / name, output / name)
        write_json(output / "config.json", {"state_files": override.state_files})
        reference = task.task_dir / "tests/reference"
        for source in sorted(reference.rglob("*")):
            relative = source.relative_to(reference)
            if (
                not source.is_file()
                or "__pycache__" in relative.parts
                or source.suffix == ".pyc"
                or source.name == ".DS_Store"
                or source.name.startswith(TRUSTED_EVIDENCE)
            ):
                continue
            if source.name == "setup_reference.py":
                copy_file(source, output / "setup_reference.py")
            else:
                copy_file(source, output / "reference" / relative)
        if override.solution is None:
            return
        copy_file(
            TEMPLATE / "solution/drivers" / f"{override.solution.module}.py",
            output / "driver.py",
        )
        for name in override.solution.data:
            copy_file(task.task_dir / name, output / "data" / Path(name).name)
        write_json(
            output / "data/driver.json",
            {"service_url": next(iter(state.values()), None)},
        )

    def _render_task_toml(self, task: UpstreamTask, control: dict[str, Any]) -> str:
        options = self.options
        metadata = task.metadata
        controller = control["role"] == "controller"
        artifact = f'{{ source = "{SUBMISSION}" }}'
        if controller:
            artifact = f'{{ source = "{SUBMISSION}", service = "{SERVICE_HOST}" }}'
        mode, hosts = options.agent_network, list(options.allowed_hosts)
        if controller and mode != "public":
            # Harbor resolves a compose service by name, but its egress proxy
            # still refuses the connection unless the host is on the allowlist.
            hosts = [SERVICE_HOST, *(hosts if mode == "allowlist" else [])]
            mode = "allowlist"
        agent_network = f'network_mode = "{mode}"'
        if mode == "allowlist":
            agent_network += f"\nallowed_hosts = {toml(hosts)}"

        override = OVERRIDES.get(task.task_id, TaskOverride())
        attribution = ""
        if override.attribution:
            attribution = f"attribution = {toml(override.attribution)}\n"

        judge_mode = "none"
        verifier_network = 'network_mode = "no-network"'
        verifier_env = ""
        if metadata.get("semantic_judge"):
            judge_mode = "deterministic-only"
            if options.judge_host:
                judge_mode = "enabled"
                verifier_network = (
                    'network_mode = "allowlist"\n'
                    f"allowed_hosts = {toml([options.judge_host])}"
                )
                verifier_env = (
                    "\n[verifier.env]\n"
                    f"HARNESSBENCH_JUDGE_BASE_URL = {toml(options.judge_base_url)}\n"
                    f"HARNESSBENCH_JUDGE_MODEL = {toml(options.judge_model)}\n"
                    'HARNESSBENCH_JUDGE_API_KEY = "${HARNESSBENCH_JUDGE_API_KEY}"\n'
                    'HARNESSBENCH_JUDGE_REQUIRED = "1"\n'
                )
        healthcheck = ""
        if control["runtime_baseline"] and not controller:
            healthcheck = (
                "\n[environment.healthcheck]\n"
                'command = "python3 /opt/harness-bench/hb_control.py start"\n'
                "timeout_sec = 120.0\n"
                "interval_sec = 2.0\n"
                "retries = 3\n"
            )
        tags = [str(tag) for tag in metadata.get("capability_tags") or []]
        return fill(
            (TEMPLATE / "task.toml").read_text(encoding="utf-8"),
            {
                "artifact": artifact,
                "harbor_task_id": task.harbor_id,
                "description": toml(task.title),
                "authors": "\n".join(
                    f"  {{ name = {toml(name)} }}," for name in AUTHORS
                ),
                "keywords": toml(["harness-bench", task.suite, *tags]),
                "source_commit": self.source_commit,
                "source_task_id": task.task_id,
                "suite": task.suite,
                "difficulty": toml(metadata["difficulty"]),
                "domain": toml(metadata["domain"]),
                "category": toml(metadata["task_category"]),
                "subcategory": toml(metadata["task_subcategory"]),
                "judge_mode": judge_mode,
                "attribution": attribution,
                "agent_timeout_sec": f"{float(task.timeout_sec):.1f}",
                "agent_network": agent_network,
                "collect_service": (
                    f'\nservice = "{SERVICE_HOST}"' if controller else ""
                ),
                "verifier_env": verifier_env,
                "verifier_network": verifier_network,
                "healthcheck": healthcheck,
            },
        )
