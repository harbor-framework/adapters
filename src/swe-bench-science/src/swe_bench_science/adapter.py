import hashlib
import json
import re
import shlex
import shutil
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

import tomli_w

TEMPLATE = Path(__file__).with_name("task-template")
DEFAULT_SELECTION = Path("selections/default-96.json")
TASK_ID = re.compile(r"[0-9]{3}")
DIGEST = re.compile(r"[^\s]+@sha256:[0-9a-f]{64}")


class SWEBenchScienceAdapter:
    def __init__(
        self,
        source_dir: Path,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        oracle_patch: Path | None = None,
        oracle_patches_dir: Path | None = None,
    ):
        self.source_dir = source_dir
        self.output_dir = output_dir
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.oracle_patch = oracle_patch
        self.oracle_patches_dir = oracle_patches_dir

    def run(self) -> None:
        selection_path = self.source_dir / DEFAULT_SELECTION
        selection = json.loads(selection_path.read_text(encoding="utf-8"))
        default_ids = selection["task_ids"]
        if (
            selection["allow_restricted_licenses"] is not False
            or not isinstance(default_ids, list)
            or not default_ids
            or not all(
                isinstance(task_id, str) and TASK_ID.fullmatch(task_id)
                for task_id in default_ids
            )
            or len(default_ids) != len(set(default_ids))
        ):
            raise ValueError(f"Invalid default selection in {DEFAULT_SELECTION}")

        ids = set(self.task_ids) if self.task_ids else set(default_ids)
        outside_default = ids.difference(default_ids)
        if outside_default:
            unexpected = ", ".join(sorted(outside_default))
            raise ValueError(f"Task IDs outside the default selection: {unexpected}")
        if self.limit is not None and self.limit < 0:
            raise ValueError("--limit must be nonnegative")

        selected = sorted(ids)[:self.limit]
        oracle_patches = self._oracle_patches(selected)
        if not selected:
            return

        self.output_dir.mkdir(parents=True, exist_ok=True)
        # Prepare every requested task before replacing any existing output.
        with TemporaryDirectory(dir=self.output_dir) as staging:
            staged = Path(staging)
            for task_id in selected:
                destination = self.output_dir / f"task_{task_id}"
                if destination.exists() and not self.overwrite:
                    raise FileExistsError(f"{destination} already exists; pass --overwrite to replace it")
                self._write_task(task_id, staged / destination.name, oracle_patches.get(task_id))

            for task_id in selected:
                task_dir = staged / f"task_{task_id}"
                destination = self.output_dir / task_dir.name
                previous = staged / f"previous-{task_id}"
                if destination.exists() and self.overwrite:
                    destination.rename(previous)
                try:
                    task_dir.rename(destination)
                except OSError:
                    if previous.exists():
                        previous.rename(destination)
                    raise

    def _oracle_patches(self, selected: list[str]) -> dict[str, Path]:
        if self.oracle_patch is not None:
            if self.oracle_patches_dir is not None or len(selected) != 1:
                raise ValueError("--oracle-patch requires exactly one selected task and no patch directory")
            patches = {selected[0]: self.oracle_patch}
        elif self.oracle_patches_dir is not None:
            patches = {
                task_id: self.oracle_patches_dir / f"task_{task_id}" / "oracle.patch"
                for task_id in selected
            }
        else:
            return {}

        missing = [
            task_id for task_id, patch in patches.items()
            if not patch.is_file() or patch.stat().st_size == 0
        ]
        if missing:
            missing_ids = ", ".join(missing)
            raise ValueError(f"Missing or empty oracle patches for {len(missing)} tasks: {missing_ids}")
        return patches

    def _write_task(self, task_id: str, task_dir: Path, oracle_patch: Path | None) -> None:
        bundle = self.source_dir / "tasks" / f"task_{task_id}"
        metadata = json.loads((bundle / "metadata.json").read_text(encoding="utf-8"))
        if (
            metadata["task_id"] != task_id
            or metadata["restricted_license"] is not False
            or metadata["material_restricted"] is not False
        ):
            raise ValueError(f"Unexpected upstream metadata for task {task_id}")

        config = tomllib.loads((bundle / "task.toml").read_text(encoding="utf-8"))
        template_config = tomllib.loads((TEMPLATE / "task.toml").read_text(encoding="utf-8"))
        expected_name = template_config["task"]["name"].format(task_id=task_id)
        if config["task"]["name"] != expected_name or config["metadata"]["task_id"] != task_id:
            raise ValueError(f"Upstream task identity does not match {expected_name}")

        environment = config["environment"]
        verifier = config["verifier"]
        verifier_environment = verifier["environment"]
        if (
            verifier["environment_mode"] != "separate"
            or config["artifacts"] != ["/logs/artifacts/model.patch"]
        ):
            raise ValueError(f"Unexpected verifier configuration for task {task_id}")
        agent_image = environment["docker_image"]
        verifier_image = verifier_environment.pop("docker_image")
        if not all(DIGEST.fullmatch(image) for image in (agent_image, verifier_image)):
            raise ValueError(f"Both images for task {task_id} must be pinned by digest")

        config["schema_version"] = template_config["schema_version"]
        # Harbor already forwards /logs/artifacts to a separate verifier.
        config.pop("artifacts", None)
        config["task"]["authors"] = template_config["task"]["authors"]
        for role in (environment, verifier_environment):
            role.pop("allow_internet", None)
            role["network_mode"] = "no-network"

        # Harbor runs a TOML collection hook where Pier uploads pre_artifacts.sh.
        # Keep the released collector body and run it in the same working directory.
        collector = (bundle / "pre_artifacts.sh").read_text(encoding="utf-8")
        workdir = shlex.quote(environment["workdir"])
        verifier["collect"] = [
            {
                "command": f"cd {workdir} && sh -c {shlex.quote(collector)}",
                "timeout_sec": 300.0,
            }
        ]

        shutil.copytree(TEMPLATE, task_dir, ignore=shutil.ignore_patterns("solution"))
        (task_dir / "task.toml").write_text(tomli_w.dumps(config), encoding="utf-8")
        shutil.copyfile(bundle / "instruction.md", task_dir / "instruction.md")
        grader_name = f"grader-{task_id}.py"
        grader = (bundle / "tests/grader.py").read_bytes()
        (task_dir / "tests" / grader_name).write_bytes(grader)

        agent_dockerfile = task_dir / "environment/Dockerfile"
        agent_content = agent_dockerfile.read_text(encoding="utf-8")
        agent_dockerfile.write_text(agent_content.format(image=agent_image), encoding="utf-8")

        verifier_dockerfile = task_dir / "tests/Dockerfile"
        verifier_content = verifier_dockerfile.read_text(encoding="utf-8")
        verifier_dockerfile.write_text(
            verifier_content.format(
                image=verifier_image,
                grader_name=grader_name,
                grader_checksum=hashlib.sha256(grader).hexdigest(),
            ),
            encoding="utf-8",
        )

        for relative in (
            "environment/public/MATERIALS.json",
            "environment/public/MATERIALS_LICENSES.md",
            "fixtures/PROVENANCE.md",
        ):
            notice = bundle / relative
            if notice.is_file():
                target = task_dir / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(notice, target)

        if oracle_patch is not None:
            solution = task_dir / "solution"
            shutil.copytree(TEMPLATE / "solution", solution)
            shutil.copyfile(oracle_patch, solution / "oracle.patch")
