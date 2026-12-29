"""Run the pinned, standard-library-only TLAPS-Bench loaders in isolation.

Both projects have a package called tlaps_bench. Running this file in a
separate interpreter also keeps upstream's top-level "common" and "evaluator"
modules out of the adapter process.
"""

import json
import re
import sys
from dataclasses import asdict
from functools import cache
from pathlib import Path


def reference(
    root: Path, spec_id: str, regions, ref: dict, oracle_dir: Path | None
) -> str | None:
    if oracle_dir is not None:
        for candidate in (
            oracle_dir / spec_id,
            (oracle_dir / spec_id).with_suffix("") / "agent/solution.tla",
        ):
            if candidate.is_file():
                return candidate.read_bytes().decode()
    if "proofs" not in ref:
        return None

    # Inclusive, one-based locations in the pinned public sources. Transplant
    # only editable bodies. Some older proofs need the new resource-limited
    # spelling for the SMT backend. Recheck all of them with the same checker.
    source = root / "source" / spec_id

    @cache
    def source_lines(filename):
        return source.with_name(filename).read_text().splitlines(keepends=True)

    def span(bounds):
        # A proof can interleave original line ranges and new proof steps.
        if isinstance(bounds, str):
            return (Path(__file__).with_name("helpers") / bounds).read_text()
        if isinstance(bounds[0], list):
            return "".join(map(span, bounds))
        # A helper can also come from a sibling stripped by the generator.
        *sibling, start, end = bounds
        lines = source_lines(sibling[0] if sibling else source.name)
        if not 1 <= start <= end <= len(lines):
            raise ValueError(f"Invalid reference range in {spec_id}: {bounds}")
        text = "".join(lines[start - 1 : end])
        # BubbleSort now imports state variables before lemmas that used the
        # same names for bound parameters. Preserve TLA+ operators such as \A.
        rename = ref.get("rename")
        if rename and end <= rename["through"]:
            names = rename["names"]
            text = re.sub(r"(?<!\\)\b\w+\b", lambda m: names.get(m[0], m[0]), text)
        if ref.get("smt"):
            text = re.sub(r"\bSMTT\(\s*\d+\s*\)|\bSMT\b", 'SMTT("r30")', text)
        for old, new in ref.get("replace", {}).items():
            text = text.replace(old, new)
        return text

    return regions.render(
        helpers="".join(map(span, ref.get("helpers", []))),
        proofs=dict(zip(regions.proof_unit_ids, map(span, ref["proofs"]), strict=True)),
    )


def export(
    root: Path,
    *,
    base_timeout: int,
    split: str,
    task_ids: list[str] | None,
    limit: int | None,
    no_oracles: bool,
    oracle_dir: str | None,
) -> list[dict]:
    # -I excludes this script's directory. Load the adapter without binding
    # the upstream project's package name, then load the pinned evaluator.
    sys.path.insert(0, str(Path(__file__).parent))
    from adapter import Module, select

    sys.path.insert(0, str(root / "src"))
    from common.proof_from_scratch_module import parse_module_task_regions
    from common.verification_budget import VerificationPolicy
    from evaluator.modes.proof_from_scratch import ProofFromScratch
    from evaluator.problem_sets import load_problem_sets

    benchmark = root / "benchmark"
    mode = ProofFromScratch(str(benchmark), "/usr/local/bin/check_proof_bin")
    # Validates the entire corpus, including dependencies, source hashes, target
    # statements and their correspondence to the theorem-level manifest.
    entries = {}
    for path in mode.get_benchmark_files():
        entry = mode.module_task_entry(path)
        entries[entry.spec.task_id] = entry
    sets = load_problem_sets(benchmark / "problem-sets.json", entries)
    references = json.loads(Path(__file__).with_name("references.json").read_bytes())
    if unknown := references.keys() - entries.keys():
        raise ValueError(f"Unknown reference specifications: {sorted(unknown)}")

    modules = []
    for group_name, group in sets.items():
        for spec_id in group.tasks:
            entry = entries[spec_id]
            ids = entry.spec.proof_unit_ids
            policy = VerificationPolicy.create(base_timeout, ids)
            ref = references.get(spec_id, {})
            modules.append(
                Module(
                    spec_id=spec_id,
                    split=group_name,
                    context=entry.context,
                    policy=policy.as_dict(),
                    instruction=mode.build_prompt(
                        Path(spec_id).name, "/opt/tlapm", "/opt/proof-libraries/tlapm"
                    ),
                    solution=None,
                    bundle=ref.get("bundle"),
                    in_catalog=bool(ref),
                    helper_steps=ref.get("helper_steps"),
                )
            )

    selected = select(modules, split, task_ids)[:limit]
    if not no_oracles:
        local = Path(oracle_dir) if oracle_dir else None
        for module in selected:
            spec_id = module.spec_id
            ids = entries[spec_id].spec.proof_unit_ids
            canonical = (Path(mode.benchmark_dir()) / spec_id).read_bytes().decode()
            regions = parse_module_task_regions(canonical, ids)
            module.solution = reference(
                root, spec_id, regions, references.get(spec_id, {}), local
            )
            if module.solution is not None:
                parsed = parse_module_task_regions(module.solution, ids)
                if parsed.fixed_segments != regions.fixed_segments:
                    raise ValueError(f"Reference changed fixed text in {spec_id}")
    return [asdict(module) for module in selected]


if __name__ == "__main__":
    json.dump(export(Path(sys.argv[1]), **json.load(sys.stdin)), sys.stdout)
