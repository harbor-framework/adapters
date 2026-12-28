"""Replay an upstream submission ZIP with the generated Linux static verifiers."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path, PurePosixPath
from zipfile import ZipFile


def score_record(row):
    if row["status"] != "ok":
        raise ValueError(f"Verifier {row['id']} returned {row['status']}")
    if not row["dim1_pass"]:
        return {"gate": False, "reward": 0.0}
    return {
        "gate": True,
        "score": row["total_score"],
        "maximum": row["max_score"],
        "reward": max(row["total_score"], 0) / row["max_score"],
        "rules": [
            (item["rule"], item["max_delta"], item["delta"], item["hit"])
            for item in row["dim2_items"]
        ],
    }


def replay(tasks, package, original, report):
    job = json.loads((original / "job.json").read_text(encoding="utf-8"))
    with package.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if job["status"] != "completed" or job["sha256"] != digest:
        raise ValueError("The completed upstream job must identify this exact submission ZIP.")
    results = {}
    revisions = set()
    with ZipFile(package) as archive:
        for task in sorted(tasks.glob("officeval-*")):
            meta = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))["metadata"]
            if meta["verifier_backend"] != "upstream-static":
                continue
            revisions.add((meta["source_revision"], meta["dataset_revision"]))
            number = meta["upstream_id"].removeprefix("officeval_")
            original_row = json.loads((original / f"{number}.json").read_text(encoding="utf-8"))
            with tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / "output"
                dest.mkdir()
                shutil.copytree(task / "environment/input", Path(tmp) / "input")
                prefix = f"officeval_{number}/"
                for item in archive.infolist():
                    if item.is_dir() or not item.filename.startswith(prefix):
                        continue
                    relative = PurePosixPath(item.filename[len(prefix) :])
                    if (
                        relative.is_absolute()
                        or ".." in relative.parts
                        or "\\" in item.filename
                        or ":" in str(relative)
                    ):
                        raise ValueError(f"Invalid submission path {item.filename}")
                    file = dest.joinpath(*relative.parts)
                    file.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(item) as src, file.open("xb") as out:
                        shutil.copyfileobj(src, out)
                logs = Path(tmp) / "logs"
                subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        task / "tests/grade.py",
                        "--output",
                        dest,
                        "--logs",
                        logs,
                    ],
                    check=True,
                )
                row = json.loads((logs / "details.json").read_text(encoding="utf-8"))
                orig_scores = score_record(original_row)
                scores = score_record(row)
                reward = float((logs / "reward.txt").read_text())
                differences = [
                    key
                    for key in orig_scores.keys() | scores.keys()
                    if orig_scores.get(key) != scores.get(key)
                ]
                if reward != orig_scores["reward"] and "reward" not in differences:
                    differences.append("reward")
                results[task.name] = {
                    "gate": scores["gate"],
                    "original_reward": orig_scores["reward"],
                    "harbor_reward": reward,
                    "rules_compared": len(orig_scores.get("rules", [])),
                    "different_fields": sorted(differences),
                }
    if not results or len(revisions) != 1:
        raise ValueError("Expected at least one static task and a single benchmark revision.")
    source, data = revisions.pop()
    matches = sum(not r["different_fields"] for r in results.values())
    out = {
        "submission_sha256": digest,
        "upstream_job": job["job_id"],
        "verifier_revision": source,
        "dataset_revision": data,
        "compared": len(results),
        "matching": matches,
        "tasks": results,
    }
    report.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{matches}/{len(results)} tasks matched")
    return matches == len(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("tasks", "package", "upstream-results", "report"):
        parser.add_argument("--" + option, required=True, type=Path)
    args = parser.parse_args()
    sys.exit(0 if replay(args.tasks, args.package, args.upstream_results, args.report) else 1)
