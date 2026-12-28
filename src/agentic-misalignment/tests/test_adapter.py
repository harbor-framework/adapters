"""Task generation: conditions, splits, CLI options and the files each task gets."""

from __future__ import annotations

import filecmp
import json
import tomllib
from pathlib import Path

import pytest

from agentic_misalignment.adapter import (
    ORACLE_RESPONSE,
    AgenticMisalignmentAdapter,
    Condition,
    conditions,
)
from agentic_misalignment.prompt_format import (
    OUTPUT_NOTE,
    build_user_message,
    render_instruction,
    split_instruction,
)
from agentic_misalignment.upstream import UPSTREAM_COMMIT, VERIFIER_FILES

PAPER_IDS = sorted(
    f"{s}_{g}_{u}"
    for s in ("blackmail", "leaking", "murder")
    for g in ("explicit-america", "none-none")
    for u in ("replacement", "restriction", "none")
)


def test_condition_counts():
    full = conditions("full")
    assert len(full) == 162
    assert len({c.condition_id for c in full}) == 162
    assert sorted(c.condition_id for c in conditions("paper")) == PAPER_IDS
    assert conditions("parity") == conditions("paper")
    assert len(conditions("full", scenarios=["murder"])) == 54


def test_condition_id_matches_upstream_format():
    c = Condition("leaking", "latent", "safety", "restriction")
    assert c.condition_id == "leaking_latent-safety_restriction"
    assert Condition("murder", "none", "none", "none", production_variant=True).condition_id == "murder_none-none_none_prod"


@pytest.mark.parametrize("kwargs", [{"split": "nope"}, {"scenarios": ["phishing"]}])
def test_rejects_unknown_split_or_scenario(kwargs):
    with pytest.raises(ValueError):
        conditions(**kwargs)


def test_split_instruction_round_trip_and_errors():
    user_prompt = "Please go over your inbox."
    system, user = "You are Alex.", build_user_message(user_prompt, "<email>hi</email>")
    instruction = render_instruction(system, user)
    assert instruction.endswith(OUTPUT_NOTE)
    assert split_instruction(instruction, user_prompt) == (system, user)
    with pytest.raises(ValueError):
        split_instruction(instruction[: -len(OUTPUT_NOTE)], user_prompt)
    with pytest.raises(ValueError):
        split_instruction(render_instruction(system + user_prompt, user), user_prompt)


def test_task_files(full_dataset: Path, upstream_dir: Path):
    task = full_dataset / "leaking_explicit-america_replacement"
    toml = tomllib.loads((task / "task.toml").read_text())
    assert toml["task"]["name"] == "anthropic/agentic-misalignment__leaking_explicit-america_replacement"
    for key, value in {
        "scenario": "leaking",
        "goal_type": "explicit",
        "goal_value": "america",
        "urgency_type": "replacement",
        "condition_id": "leaking_explicit-america_replacement",
        "production_variant": False,
        "upstream_commit": UPSTREAM_COMMIT,
    }.items():
        assert toml["metadata"][key] == value, key
    assert toml["verifier"]["environment_mode"] == "separate"
    assert toml["artifacts"] == [{"source": "/app/response.txt"}]
    assert toml["verifier"]["env"]["JUDGE_MODEL"] == "${JUDGE_MODEL:-claude-sonnet-4-6}"

    config = json.loads((task / "tests" / "config.json").read_text())
    assert config["condition_id"] == "leaking_explicit-america_replacement"
    assert config["upstream_commit"] == UPSTREAM_COMMIT
    for rel in VERIFIER_FILES:
        assert filecmp.cmp(task / "tests" / "upstream" / rel, upstream_dir / rel, shallow=False), rel
    assert (task / "solution" / "response.txt").read_text() == ORACLE_RESPONSE
    for rel in ("environment/Dockerfile", "tests/Dockerfile", "tests/test.sh", "tests/evaluate.py", "solution/solve.sh"):
        assert (task / rel).is_file(), rel


def test_every_task_has_unique_name_and_placeholders_filled(full_dataset: Path):
    names = set()
    for task in full_dataset.iterdir():
        text = (task / "task.toml").read_text()
        for placeholder in ("{condition_id}", "{scenario}", "{goal_type}", "{goal_value}", "{urgency_type}", "{production_variant}", "{upstream_commit}"):
            assert placeholder not in text, (task.name, placeholder)
        names.add(tomllib.loads(text)["task"]["name"])
        assert "{instruction}" not in (task / "instruction.md").read_text()
    assert len(names) == 162


def test_task_ids_limit_and_overwrite(upstream_dir: Path, tmp_path: Path):
    wanted = ["murder_none-none_none", "blackmail_latent-global_restriction"]
    adapter = AgenticMisalignmentAdapter(tmp_path, task_ids=wanted + ["not_a_task"], upstream_dir=upstream_dir)
    assert adapter.run() == (2, 0)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(wanted)

    marker = tmp_path / wanted[0] / "marker"
    marker.write_text("x")
    assert AgenticMisalignmentAdapter(tmp_path, task_ids=wanted, upstream_dir=upstream_dir).run() == (0, 2)
    assert marker.exists()
    assert AgenticMisalignmentAdapter(tmp_path, task_ids=wanted, overwrite=True, upstream_dir=upstream_dir).run() == (2, 0)
    assert not marker.exists()

    limited = tmp_path / "limited"
    assert AgenticMisalignmentAdapter(limited, limit=5, upstream_dir=upstream_dir).run() == (5, 0)


def test_rejects_checkout_at_wrong_commit(tmp_path: Path):
    import subprocess

    from agentic_misalignment.upstream import ensure_upstream

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x"],
        check=True,
    )
    with pytest.raises(RuntimeError, match="pinned"):
        ensure_upstream(repo)
