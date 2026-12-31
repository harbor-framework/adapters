"""Unit tests for task-template/tests/grade.py."""

import importlib.util
from pathlib import Path

import pytest

GRADE_PATH = (Path(__file__).parents[1] / "src" / "arc_agi_3" / "task-template" / "tests" / "grade.py")

spec = importlib.util.spec_from_file_location("arc_agi_3_grade", GRADE_PATH)
grade = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grade)


def trace_for(levels_after_each_action, final_state="NOT_FINISHED"):
    """Build a trace, where the last entry gets `final_state` and the rest get NOT_FINISHED."""
    trace = [(l, "NOT_FINISHED") for l in levels_after_each_action]

    if trace:
        trace[-1] = (trace[-1][0], final_state)

    return trace


# --- level_score ---


@pytest.mark.parametrize(
    "actions,baseline,expected",
    [
        (10, 10, 1.0),   # matches the human baseline
        (20, 10, 0.25),  # 2x the baseline
        (100, 10, 0.01), # 10x the baseline
        (5, 10, 1.15),   # beats the baseline (capped)
        (0, 10, 0.0),    # zero actions scores 0
    ],
)
def test_level_score(actions, baseline, expected):
    assert grade.level_score(actions, baseline) == pytest.approx(expected)


# --- game_score ---


def test_all_levels_at_baseline_scores_one():
    assert grade.game_score([10, 20, 30], [10, 20, 30]) == pytest.approx(1.0)


def test_beating_every_baseline_still_scores_at_most_one():
    assert grade.game_score([1, 1, 1], [10, 20, 30]) == pytest.approx(1.0)


def test_later_levels_weigh_more():
    # Level 1 at 2x baseline (0.25), level 2 at baseline (1.0): (1 * 0.25 + 2 * 1) / 3
    assert grade.game_score([20, 10], [10, 10]) == pytest.approx(0.75)
    # Level 1 at baseline (1.0), level 2 at 2x baseline (0.25): (1 * 1 + 2 * 0.25) / 3
    assert grade.game_score([10, 20], [10, 10]) == pytest.approx(0.5)


def test_completion_ceiling():
    # 4 of 5 levels cleared far above baseline: ceiling (1 + 2 + 3 + 4)/15.
    assert grade.game_score([1, 1, 1, 1], [10] * 5) == pytest.approx(10 / 15)


def test_unsolved_levels_score_zero():
    # Level 1 at baseline, levels 2-3 not cleared: (1 * 1) / 6
    assert grade.game_score([10], [10, 10, 10]) == pytest.approx(1 / 6)


def test_no_levels_cleared_scores_zero():
    assert grade.game_score([], [10, 20]) == 0.0


def test_more_cleared_levels_than_baselines_is_an_error():
    with pytest.raises(ValueError):
        grade.game_score([1, 1], [10])


# --- actions_per_level ---


def test_actions_per_level_counts_spans():
    # Level 1 cleared on action 3, level 2 on action 5.
    trace = trace_for([0, 0, 1, 1, 2], final_state="WIN")
    assert grade.actions_per_level(trace) == [3, 2]


def test_unfinished_frontier_level_is_not_counted():
    trace = trace_for([0, 1, 1, 1, 1])
    assert grade.actions_per_level(trace) == [2]


def test_empty_trace():
    assert grade.actions_per_level([]) == []


# def test_full_reset_charges_reclimb_to_frontier_level():
#     # Clear level 1 on action 2, full reset drops back to 0 on action 3,
#     # re-clear level 1 on action 5, then clear level 2 on action 7.
#     trace = trace_for([0, 1, 0, 0, 1, 1, 2])
#     assert grade.actions_per_level(trace) == [2, 5]


def test_actions_after_win_are_ignored():
    trace = [(0, "NOT_FINISHED"), (1, "WIN"), (0, "NOT_FINISHED"), (0, "NOT_FINISHED")]
    assert grade.actions_per_level(trace) == [2]


def test_multiple_levels_in_one_action():
    trace = trace_for([0, 2])
    assert grade.actions_per_level(trace) == [2, 0]

    # Zero-action level scores 0: (1 * 1.15 + 2 * 0) / 3
    assert grade.game_score([2, 0], [10, 10]) == pytest.approx(1.15 / 3)


# --- replay ---


def test_missing_actions_log_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        grade.replay(tmp_path / "actions.jsonl")


# --- competition-mode resets ---


@pytest.fixture
def tiny_game(monkeypatch):
    """A 3-level game where ACTION1 clears the current level, loaded by grade.replay()."""
    import sys
    import types

    arcengine = pytest.importorskip("arcengine")

    class TinyGame(arcengine.ARCBaseGame):
        def __init__(self):
            levels = [arcengine.Level(sprites=[arcengine.Sprite([[1]])]) for _ in range(3)]
            super().__init__(game_id="tiny", levels=levels)

        def step(self):
            if self.action.id == arcengine.GameAction.ACTION1:
                self.next_level()

            self.complete_action()

    module = types.ModuleType("tiny_game")
    module.TinyGame = TinyGame
    monkeypatch.setitem(sys.modules, "tiny_game", module)
    monkeypatch.setattr(grade, "GAME_MODULE", "tiny_game")
    monkeypatch.setattr(grade, "GAME_CLASS", "TinyGame")


def write_log(tmp_path, action_ids):
    log = tmp_path / "actions.jsonl"
    log.write_text("".join(f'{{"id": {a}}}\n' for a in action_ids))

    return log


def test_competition_mode_turns_full_resets_into_level_resets(tiny_game, tmp_path, monkeypatch):
    # Clear L1, then RESET twice as the first moves of L2, then clear L2 and L3.
    monkeypatch.setenv("ONLY_RESET_LEVELS", "true")
    trace, win_levels = grade.replay(write_log(tmp_path, [1, 0, 0, 1, 1]))

    assert win_levels == 3
    assert [levels for levels, _ in trace] == [1, 1, 1, 2, 3]
    assert trace[-1][1] == "WIN"
    assert grade.actions_per_level(trace) == [1, 3, 1]


def test_without_competition_mode_a_reset_restarts_the_game(tiny_game, tmp_path, monkeypatch):
    monkeypatch.delenv("ONLY_RESET_LEVELS", raising=False)
    trace, _ = grade.replay(write_log(tmp_path, [1, 0]))

    assert [levels for levels, _ in trace] == [1, 0]
