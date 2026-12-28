import json
from pathlib import Path

import parity_helpers  # noqa: F401 (installs parity/ on sys.path)
import pytest

# isort: split
from replay_harbor import ANSWER, MANIFEST, PUBLISHED_LOGS, replay_jobs

TASK = "scenario-1"


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def _trial(tmp_path: Path, *, submitted: bool = True) -> tuple[Path, Path]:
    tasks = tmp_path / "tasks"
    key = tasks / TASK / "tests/ground_truth.yaml"
    key.parent.mkdir(parents=True)
    key.write_text("groups: [{id: ad, kind: Pod, name: ad, root_cause: true}]\n")
    trial = tmp_path / "1" / f"{TASK}__saved"
    rewards = {
        "reward": 0.0,
        "answer_format_valid": float(submitted),
        "answer_recovered_from_transcript": 0.0,
        "turn_count": 1.0,
    }
    _write_json(
        trial / "result.json",
        {
            "trial_name": trial.name,
            "task_name": f"example/itbench__{TASK}",
            "agent_info": {"name": "stirrup"},
            "verifier_result": {"rewards": rewards},
        },
    )
    _write_json(trial / "verifier/reward.json", rewards)
    _write_json(
        trial / MANIFEST,
        [
            {
                "source": "/workspace/answer.json",
                "status": "ok" if submitted else "failed",
            }
        ],
    )
    _write_json(
        trial / PUBLISHED_LOGS / "trajectory.json",
        {"steps": [{"source": "agent", "message": "done"}]},
    )
    if submitted:
        _write_json(
            trial / ANSWER,
            {
                "contributing_factors": [
                    {"name": "default/Pod/ad", "reasoning": "evidence"}
                ]
            },
        )
    return tasks, trial


def test_replays_real_verifier_without_overwriting_source(tmp_path: Path):
    tasks, trial = _trial(tmp_path)
    output = tmp_path / "replay"
    source = (trial / "result.json").read_bytes()
    assert replay_jobs([trial.parent], tasks, {TASK}, output, set()) == {
        "1": {TASK: 1.0}
    }
    provenance = json.loads((output / "1" / trial.name / "result.json").read_text())[
        "offline_replay"
    ]
    assert provenance["source_reward"] == 0.0
    assert set(provenance["verifier_sha256"]) == {"grade.py", "matching.py"}
    assert (trial / "result.json").read_bytes() == source
    with pytest.raises(ValueError, match="must be new"):
        replay_jobs([trial.parent], tasks, {TASK}, output, set())


def test_requires_confirmed_non_submission(tmp_path: Path):
    tasks, trial = _trial(tmp_path, submitted=False)
    output = tmp_path / "replay"
    with pytest.raises(ValueError, match="declared submission status"):
        replay_jobs([trial.parent], tasks, {TASK}, output, set())
    assert not output.exists()
    assert replay_jobs([trial.parent], tasks, {TASK}, output, {f"1/{TASK}"}) == {
        "1": {TASK: 0.0}
    }


def test_bad_grading_key_is_not_a_zero_score(tmp_path: Path):
    tasks, trial = _trial(tmp_path)
    (tasks / TASK / "tests/ground_truth.yaml").write_text("groups: [")
    output = tmp_path / "replay"
    with pytest.raises(ValueError, match="failed to load ground_truth.yaml"):
        replay_jobs([trial.parent], tasks, {TASK}, output, set())
    assert not output.exists()


def test_rejects_duplicate_trials(tmp_path: Path):
    tasks, trial = _trial(tmp_path)
    duplicate = trial.with_name(f"{TASK}__duplicate")
    duplicate.mkdir()
    (duplicate / "result.json").write_bytes((trial / "result.json").read_bytes())
    with pytest.raises(ValueError, match="duplicate trial"):
        replay_jobs([trial.parent], tasks, {TASK}, tmp_path / "replay", set())
