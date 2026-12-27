"""Generate Harbor tasks from the pinned VisSearch-Bench English test split."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from .vendor.vissearch_bench.data import DATASET_ID, DATASET_REVISION, load_tasks


class VisSearchBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        *,
        overwrite: bool = False,
        limit: int | None = None,
        task_ids: list[str] | None = None,
        split: str = "full",
        data_path: Path | None = None,
        agent_profile: str = "direct",
    ) -> None:
        self.output_dir = Path(output_dir)
        self.overwrite = overwrite
        self.limit = limit
        self.task_ids = [int(value) for value in task_ids] if task_ids else None
        self.split = split
        self.data_path = data_path
        self.agent_profile = agent_profile

    def run(self) -> None:
        if self.split == "parity":
            selected = self._parity_ids()
            if self.task_ids is not None:
                selected = [task_id for task_id in selected if task_id in self.task_ids]
            task_ids = selected
        else:
            task_ids = self.task_ids

        tasks = load_tasks(
            self.data_path or DATASET_ID,
            revision=DATASET_REVISION,
            ids=task_ids,
            limit=self.limit,
            cache_dir=self.output_dir.parent / ".cache" / "vissearch-bench",
        )
        if self.split == "full" and self.task_ids is None and self.limit is None and len(tasks) != 204:
            raise ValueError(f"Expected the complete 204-task release, received {len(tasks)}")

        template_root = Path(__file__).parent / "task-template"
        for task in tasks:
            task_dir = self.output_dir / f"vissearch-bench-{task['id']}"
            if task_dir.exists():
                if not self.overwrite:
                    print(f"Preserving existing task directory: {task_dir}")
                    continue
                raise FileExistsError(
                    f"Refusing to replace existing task directory: {task_dir}. "
                    "Choose a fresh output directory."
                )

            task_dir.mkdir(parents=True)
            for source in template_root.iterdir():
                destination = task_dir / source.name
                if source.is_dir():
                    shutil.copytree(source, destination)
                else:
                    shutil.copy2(source, destination)

            image_dir = task_dir / "images"
            image_dir.mkdir()
            image_names = []
            for index, source in enumerate(task["_image_paths"], start=1):
                image_name = f"input-{index}{source.suffix.lower() or '.png'}"
                shutil.copy2(source, image_dir / image_name)
                image_names.append(image_name)

            question = task["question_en"].strip()
            (task_dir / "instruction.md").write_text(
                question + "\n\nSave your final answer in `/workspace/answer.md`.\n",
                encoding="utf-8",
            )
            task_config = task_dir / "task.toml"
            task_config.write_text(
                task_config.read_text(encoding="utf-8").replace(
                    "{task_id}", f"{task['id']:03d}"
                ),
                encoding="utf-8",
            )

            (task_dir / "solution" / "answer.md").write_bytes(task["answer"].encode("utf-8"))
            profile = self.agent_profile
            reference = {
                "id": task["id"],
                "question_en": task["question_en"],
                "answer": task["answer"],
                "accuracy_prompt": task["accuracy_prompt"],
                "process_score_prompt": task["Process Score"],
                "category_name": task.get("category_name", ""),
                "domain": task.get("domain", ""),
            }
            reference.update(
                {
                    "agent_profile": profile,
                    "image_paths": image_names,
                }
            )
            (task_dir / "tests" / "reference.json").write_text(
                json.dumps(reference, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            (task_dir / "tests" / "profile.json").write_text(
                json.dumps(self._profile("VISSEARCH_MODEL"), indent=2) + "\n",
                encoding="utf-8",
            )
            (task_dir / "tests" / "judge-profile.json").write_text(
                json.dumps(self._profile("VISSEARCH_JUDGE_MODEL"), indent=2) + "\n",
                encoding="utf-8",
            )
            shutil.copytree(
                Path(__file__).parent / "vendor" / "vissearch_bench",
                task_dir / "tests" / "vissearch_bench",
            )

        print(f"Generated {len(tasks)} task(s) in {self.output_dir}")

    @staticmethod
    def _profile(model_env: str) -> dict[str, object]:
        return {
            "provider": "openai",
            "model_env": model_env,
            "api_key_env": "OPENAI_API_KEY",
            "base_url_env": "OPENAI_BASE_URL",
            "max_tokens": 16384 if model_env == "VISSEARCH_JUDGE_MODEL" else 8192,
            "temperature": 0,
            "timeout": 180,
        }

    def _parity_ids(self) -> list[int]:
        data_path = self.data_path or DATASET_ID
        rows = load_tasks(
            data_path,
            revision=DATASET_REVISION,
            limit=None,
            include_images=False,
            cache_dir=self.output_dir.parent / ".cache" / "vissearch-bench",
        )
        families: dict[str, list[int]] = {}
        for row in rows:
            family = str(row.get("category_name", "unknown"))
            families.setdefault(family, []).append(row["id"])
        if len(families) != 5:
            raise ValueError(f"Expected five published task families, found {len(families)}")
        return [task_id for family in families.values() for task_id in family[:3]]
