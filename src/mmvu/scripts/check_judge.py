"""Prepare judge-only validation inputs offline or compare saved verdicts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def prepare(source: Path, published: Path, target: Path) -> None:
    data = json.loads((source / "data/validation.json").read_text())
    questions = {q["id"]: q for q in data}
    archive = json.loads(published.read_text())
    # Preserve the published question, choices and gold even if revised later.
    historical = [
        {
            "id": row["id"],
            "question_type": questions[row["id"]]["question_type"],
            "question": row["question"],
            "choices": row["choices"],
            "answer": row["ground_truth_answer"],
            "response": row["response"],
            "published_correct": row["correct"],
        }
        for row in archive
        if (row["response"] or "").strip()
    ]
    wrong = {"validation_0": "A jump cut", "validation_1": "B"}
    cases = {
        "historical": historical,
        "negative": [dict(questions[k], response=v) for k, v in wrong.items()],
        "oracle": [dict(q, response=q["answer"]) for q in data],
    }
    if target.resolve().is_relative_to(source.resolve()):
        raise ValueError("write controls outside source checkout")
    target.mkdir(parents=True, exist_ok=False)
    for name, rows in cases.items():
        (target / f"{name}.json").write_text(json.dumps(rows, indent=2) + "\n")
        print(name, len(rows))


def report(inputs: Path, results: Path) -> None:
    failed = []
    for name in ("negative", "oracle", "historical"):
        filename = name + ".json"
        rows = json.loads((inputs / filename).read_text())
        verdicts = json.loads((results / filename).read_text())
        if not rows:
            raise ValueError(f"empty {name} controls")
        changed = []
        unresolved = {}
        flips: dict[str, int] = {}
        for row, verdict in zip(rows, verdicts, strict=True):
            if row["id"] != verdict["id"] or row["response"] != verdict["response"]:
                raise ValueError(f"unresolved or mismatched verdict for {row['id']}")
            if verdict.get("judge_failed") is not False or not isinstance(
                verdict.get("correct"), bool
            ):
                unresolved[row["id"]] = verdict.get("judge_error")
                continue
            if verdict["correct"] != row.get("published_correct", name == "oracle"):
                changed.append(row["id"])
                direction = "gain" if verdict["correct"] else "loss"
                key = f"{row['question_type']} {direction}"
                flips[key] = flips.get(key, 0) + 1
        if unresolved:
            print(name, "unresolved", len(unresolved), unresolved)
            failed.extend(unresolved)
        if name == "historical":
            print("verdict flips", flips)
        elif changed:
            failed.extend(changed)
        print(
            name,
            "agreement",
            len(rows) - len(unresolved) - len(changed),
            "/",
            len(rows) - len(unresolved),
            "disagreements",
            changed,
        )

    if failed:
        raise ValueError(f"failed controls {failed}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path)
    parser.add_argument("--published", type=Path)
    parser.add_argument("--results", type=Path)
    args = parser.parse_args()
    if args.results:
        report(args.inputs, args.results)
    elif args.source_dir and args.published:
        prepare(args.source_dir, args.published, args.inputs)
    else:
        parser.error(
            "provide --source-dir and --published to prepare, or --results to compare"
        )
