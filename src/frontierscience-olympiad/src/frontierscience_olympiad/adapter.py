import hashlib
import json
import shutil
import urllib.request
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

REV = "25ed67db7da8f4591484e764008ff585544f5a30"
URL = f"https://huggingface.co/datasets/openai/frontierscience/resolve/{REV}/olympiad/test.jsonl"
DIGEST = "450e7fceb53c8140283a752f0d62a3abc69a85e252d4dbbd5d9dfbfb762db4e4"
TEMPLATE = Path(__file__).with_name("task-template")


def records(source):
    if source:
        data = source.read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=90) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("Unexpected Olympiad dataset checksum")
    counts = Counter()
    for line in data.splitlines():
        row = json.loads(line)
        content = "{task_group_id}:{problem}:{answer}".format(**row)
        key = hashlib.sha256(content.encode()).hexdigest()
        index = counts[key]
        counts[key] += 1
        sid = f"{key}_{index}" if index else key
        name = f"fso-{row['subject']}-{key[:16]}" + (f"-{index}" if index else "")
        yield name, sid, row


@dataclass
class FrontierScienceOlympiadAdapter:
    output_dir: Path
    source: Path | None = None
    task_ids: list[str] | None = None
    limit: int | None = None
    overwrite: bool = False
    prebuilt: bool = False

    def run(self):
        rows = list(records(self.source))
        ids = {v for name, sid, _ in rows for v in (name, sid)}
        requested = {i for group in self.task_ids or [] for i in group.split(",")}
        if requested - ids or (self.limit is not None and self.limit < 1):
            raise ValueError(f"Invalid limit or unknown IDs: {requested - ids}")
        selected = [r for r in rows if not requested or requested.intersection(r[:2])]
        for name, sid, row in selected[:self.limit]:
            dest = self.output_dir / name
            if dest.exists():
                if not self.overwrite:
                    raise FileExistsError(dest)
                if dest.is_symlink() or sid not in (dest / "task.toml").read_text():
                    raise ValueError(f"Unrecognized task: {dest}")
                shutil.rmtree(dest)
            shutil.copytree(TEMPLATE, dest)
            if self.prebuilt:
                images = TEMPLATE.parent / "prebuilt"
                shutil.copyfile(images / "agent.Dockerfile", dest / "environment/Dockerfile")
                shutil.copyfile(images / "verifier.Dockerfile", dest / "tests/Dockerfile")
            config = dest / "task.toml"
            config.write_text(config.read_text().replace("@name@", name)
                              .replace("@id@", sid).replace("@subject@", row["subject"]))
            instruction = dest / "instruction.md"
            instruction.write_text(instruction.read_text().replace("@problem@", row["problem"]))
            (dest / "solution/answer.txt").write_text(row["answer"])
            (dest / "tests/sample.json").write_text(json.dumps(row))
