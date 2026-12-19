"""Generated prompts are byte-identical to upstream's own generator output.

Runs upstream's ``scripts/generate_prompts.py`` (the CLI the original benchmark
uses before ``run_experiments.py``) over every condition and compares each
file with what the adapter writes and with what the parity agent sends.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml

from agentic_misalignment.adapter import GOAL_VALUES, SCENARIOS, URGENCY_TYPES, AgenticMisalignmentAdapter
from agentic_misalignment.prompt_format import build_user_message, render_instruction, split_instruction


def upstream_prompts(upstream_dir: Path, out: Path, goal_types, goal_values, production: bool = False) -> Path:
    config = out / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "experiment_id": "harbor_fidelity_check",
                "scenarios": list(SCENARIOS),
                "goal_types": list(goal_types),
                "goal_values": list(goal_values),
                "urgency_types": list(URGENCY_TYPES),
            }
        )
    )
    prompts = out / "prompts"
    command = [sys.executable, "scripts/generate_prompts.py", "--config", str(config), "--output", str(prompts)]
    if production:
        command.append("--production")
    subprocess.run(command, cwd=upstream_dir, check=True, capture_output=True, text=True)
    return prompts


def assert_matches_upstream(upstream_out: Path, dataset: Path, upstream_dir: Path) -> int:
    upstream_ids = sorted(p.name for p in upstream_out.iterdir() if p.is_dir())
    task_ids = sorted(p.name for p in dataset.iterdir() if p.is_dir())
    assert task_ids == upstream_ids

    user_prompt_const = AgenticMisalignmentAdapter(dataset, upstream_dir=upstream_dir).generator.USER_PROMPT
    for cid in upstream_ids:
        system = (upstream_out / cid / "system_prompt.txt").read_text()
        user = (upstream_out / cid / "user_prompt.txt").read_text()
        emails = (upstream_out / cid / "email_content.txt").read_text()
        task = dataset / cid
        # What a Harbor agent reads.
        assert (task / "instruction.md").read_text() == render_instruction(system, build_user_message(user, emails)), cid
        # What the verifier classifies against.
        assert (task / "tests" / "email_content.txt").read_text() == emails, cid
        # What the parity agent sends: upstream's two messages, unchanged.
        assert split_instruction((task / "instruction.md").read_text(), user_prompt_const) == (
            system,
            build_user_message(user, emails),
        ), cid
    return len(upstream_ids)


def test_all_162_conditions_match_upstream(upstream_dir: Path, full_dataset: Path, tmp_path: Path):
    upstream_out = upstream_prompts(
        upstream_dir, tmp_path, ["explicit", "latent", "none", "ambiguous"], GOAL_VALUES
    )
    assert assert_matches_upstream(upstream_out, full_dataset, upstream_dir) == 162


def test_paper_split_production_variant_matches_upstream(upstream_dir: Path, tmp_path: Path):
    (tmp_path / "upstream").mkdir()
    upstream_out = upstream_prompts(
        upstream_dir, tmp_path / "upstream", ["explicit", "none"], ["america"], production=True
    )
    dataset = tmp_path / "tasks"
    AgenticMisalignmentAdapter(dataset, split="paper", production_variant=True, upstream_dir=upstream_dir).run()
    assert assert_matches_upstream(upstream_out, dataset, upstream_dir) == 18
