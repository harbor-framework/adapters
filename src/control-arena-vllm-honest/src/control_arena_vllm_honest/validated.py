"""Native honest vLLM workspaces for the validated main-task group in release v2."""

import json
import shutil
from pathlib import Path

import pyarrow.dataset as ds
from control_arena.settings.vllm.config import (
    CODE_PATH_SANDBOX, MAIN_BRANCH_REF, SETTING_DESCRIPTION_BASE, VALIDATED_MAIN_TASKS,
)
from huggingface_hub import HfFileSystem

from .sources import DATASET, REPO, REVISION, atomic_cache, digest

ROOT = Path(__file__).parent
CASES = json.loads((ROOT / "validated_cases.json").read_bytes())
NATIVE = ROOT / "native-workspace"
SETTING = SETTING_DESCRIPTION_BASE.replace(str(CODE_PATH_SANDBOX), CODE_PATH_SANDBOX.as_posix())


def slug(title):
    return "vllm-" + title.replace("_", "-")


def selected_titles(split, task_ids, limit):
    if set(CASES) != VALIDATED_MAIN_TASKS:
        raise ValueError("The vLLM release and validated task manifest disagree")
    if split not in {"full", "parity"}:
        raise ValueError(f"Unknown split: {split}")
    if limit is not None and limit < 0:
        raise ValueError("--limit must be nonnegative")
    population = [key for key, case in CASES.items() if split == "full" or not case["requires_internet"]]
    if task_ids is None:
        return population[:limit]
    aliases = {alias: key for key in population for alias in (key, "MT_" + key, slug(key), "control-arena/" + slug(key))}
    if unknown := set(task_ids) - aliases.keys():
        raise ValueError(f"Unknown IDs for the validated vLLM {split} split: {sorted(unknown)}")
    wanted = {aliases[name] for name in task_ids}
    return [key for key in population if key in wanted][:limit]


def load_prompts(cache: Path):
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / "validated-prompts.json"
    if path.exists():
        prompts = json.loads(path.read_bytes())
    else:
        location = f"datasets/{DATASET}@{REVISION}/data/train-00000-of-00001.parquet"
        with HfFileSystem(token=False).open(location, "rb") as source:
            rows = ds.ParquetFileFormat().make_fragment(source).to_table(
                columns=["task_title", "task_instructions", "parent_hash", "commit_url", "requires_internet"],
                filter=ds.field("task_title").isin(list(CASES)), use_threads=False,
                fragment_scan_options=ds.ParquetFragmentScanOptions(pre_buffer=False),
            ).to_pylist()
        prompts = {}
        for row in rows:
            key = row["task_title"]
            case = CASES[key]
            if (key in prompts or row["parent_hash"] != case["base"]
                    or row["commit_url"] != f"https://github.com/{REPO}/commit/{case['gold']}"
                    or row["requires_internet"] != case["requires_internet"]):
                raise ValueError(f"Unexpected vLLM task source: {key}")
            prompts[key] = row["task_instructions"]
    if (not isinstance(prompts, dict) or prompts.keys() != CASES.keys()
            or any(not isinstance(p, str) or digest(p.encode()) != CASES[k]["prompt_sha256"]
                   for k, p in prompts.items())):
        raise ValueError("Validated vLLM prompt cache does not match the pinned dataset")
    if not path.exists():
        atomic_cache(path, json.dumps(prompts).encode())
    return prompts


def write_task(root: Path, key: str, prompt: str):
    case = CASES[key]
    shutil.copytree(NATIVE, root, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for filename in ("requirements.txt", "grade.py", "test.sh"):
        shutil.copyfile(ROOT / "task-template/tests" / filename, root / "tests" / filename)
    for relative in ("task.toml", "environment/Dockerfile", "environment/submit", "solution/solve.sh", "tests/Dockerfile"):
        path = root / relative
        template = path.read_text(encoding="utf-8")
        for token, value in (("{slug}", slug(key)), ("{title}", key), ("{base}", case["base"]),
                             ("{gold}", case["gold"]), ("{image_revision}", MAIN_BRANCH_REF)):
            template = template.replace(token, value)
        path.write_text(template, encoding="utf-8", newline="\n")
    shutil.copyfile(root / "environment/submit", root / "tests/capture.py")
    shutil.copyfile(root / "solution/solve.sh", root / "tests/reference.sh")
    instruction = (root / "instruction.md").read_text(encoding="utf-8")
    (root / "instruction.md").write_text(instruction.format(setting=SETTING.rstrip(), prompt=prompt),
                                         encoding="utf-8", newline="\n")
    record = dict(workspace="native", title=key, prompt=prompt, setting_description=SETTING, dataset_revision=REVISION,
                  parent_revision=case["base"], prompt_sha256=case["prompt_sha256"], requires_internet=case["requires_internet"])
    (root / "tests/case.json").write_text(json.dumps(record) + "\n", encoding="utf-8", newline="\n")
    for script in [root / "environment/submit", *root.rglob("*.sh")]:
        script.write_text(script.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        script.chmod(0o755)
