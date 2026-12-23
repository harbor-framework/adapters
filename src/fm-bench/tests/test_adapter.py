"""Unit tests for the parts of the adapter that need neither Harbor nor Docker.

    cd src/fm-bench && uv run python -m pytest

The task-generation tests read the FM-Bench engine from a checkout. Set
FMBENCH_ROOT to one at the commit pinned in adapter.py; without it they are
skipped.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

import pytest

from fm_bench import adapter as adapter_mod
from fm_bench import main as main_mod
from fm_bench.adapter import TASK_ID, AdapterError, FMBenchAdapter, tree_hash
from fm_bench.remote_game import RemoteGame

# --- RemoteGame ---------------------------------------------------------------

class Refused(Exception):
    """Stands in for engine.actions.validate.ValidationError(code, hint)."""


class Transport:
    """Records every rpc call and answers from a queue."""

    def __init__(self, *answers: dict):
        self.calls: list[tuple[str | None, dict]] = []
        self.answers = list(answers)

    def __call__(self, name: str | None, args: dict) -> dict:
        self.calls.append((name, args))
        return self.answers.pop(0)


def test_start_reads_the_packet_with_a_null_name():
    rpc = Transport({"stop_id": "s0001", "date": "Y1"})
    game = RemoteGame(rpc, Refused)
    assert game.start() == {"stop_id": "s0001", "date": "Y1"}
    # None, not a string: no tool name a model can emit selects the packet
    assert rpc.calls == [(None, {})]
    assert game.world.current_stop_id == "s0001"


def test_call_tool_forwards_any_name_and_returns_the_envelope():
    unknown = {"ok": False, "error": {"code": "unknown_tool"}}
    rpc = Transport({"ok": True, "data": 1}, unknown, {"ok": True})
    game = RemoteGame(rpc, Refused)
    args = {"player": "P1"}
    assert game.call_tool("get_player", args) == {"ok": True, "data": 1}
    # a tool the engine does not know, even one named like the packet request,
    # goes to the engine and comes back as its error envelope
    assert game.call_tool("packet") is unknown
    assert game.call_tool("get_table", None) == {"ok": True}
    assert rpc.calls == [("get_player", {"player": "P1"}), ("packet", {}),
                         ("get_table", {})]
    assert rpc.calls[0][1] is not args  # the caller's dict is not shared


def test_advance_returns_the_next_packet():
    rpc = Transport({"stop_id": "s0001"},
                    {"ok": True, "data": {"stop_id": "s0002", "game_over": False}})
    game = RemoteGame(rpc, Refused)
    game.start()
    assert game.advance() == {"stop_id": "s0002", "game_over": False}
    assert rpc.calls[-1] == ("advance", {})
    assert game.world.current_stop_id == "s0002"


def test_advance_refused_raises_the_engine_error_type():
    rpc = Transport({"stop_id": "s0001"},
                    {"ok": False, "error": {"code": "draft_pending", "hint": "pick first"}},
                    {"ok": False})
    game = RemoteGame(rpc, Refused)
    game.start()
    with pytest.raises(Refused) as e:
        game.advance()
    assert e.value.args == ("draft_pending", "pick first")
    with pytest.raises(Refused) as e:
        game.advance()
    assert e.value.args == ("advance_refused", "advance refused")
    assert game.world.current_stop_id == "s0001"  # the stop did not change


def test_final_result_only_after_game_over():
    result = {"s_final": 12.5, "settle_reason": "completed"}
    rpc = Transport({"stop_id": "s0001"},
                    {"ok": True, "data": {"stop_id": "end", "game_over": True,
                                          "result": result}})
    game = RemoteGame(rpc, Refused)
    assert game.final_result() == {"settle_reason": "unfinished", "s_final": None}
    game.start()
    assert game.final_result() == {"settle_reason": "unfinished", "s_final": None}
    game.advance()
    assert game.final_result() == result
    assert game.final_result() is not result


# --- tree_hash ----------------------------------------------------------------

def _tree(root: Path) -> Path:
    (root / "engine" / "sub").mkdir(parents=True)
    (root / "engine" / "a.py").write_bytes(b"A = 1\n")
    (root / "engine" / "sub" / "b.py").write_bytes(b"B = 2\n")
    (root / "score").mkdir()
    (root / "score" / "c.py").write_bytes(b"C = 3\n")
    (root / "params.yaml").write_bytes(b"k: 1\n")
    return root


def test_tree_hash_is_stable_and_ignores_caches(tmp_path):
    a = _tree(tmp_path / "a")
    b = _tree(tmp_path / "b")
    assert tree_hash(a) == tree_hash(b)
    assert len(tree_hash(a)) == 64
    (a / "engine" / "__pycache__").mkdir()
    (a / "engine" / "__pycache__" / "a.cpython-311.pyc").write_bytes(b"\0")
    (a / "notes.txt").write_bytes(b"not part of the engine")
    assert tree_hash(a) == tree_hash(b)


def test_tree_hash_sees_content_and_path_changes(tmp_path):
    a = _tree(tmp_path / "a")
    base = tree_hash(a)
    (a / "params.yaml").write_bytes(b"k: 2\n")
    changed = tree_hash(a)
    assert changed != base
    (a / "params.yaml").write_bytes(b"k: 1\n")
    assert tree_hash(a) == base
    (a / "engine" / "a.py").rename(a / "engine" / "z.py")
    assert tree_hash(a) != base


def test_tree_hash_parts(tmp_path):
    a = _tree(tmp_path / "a")
    only_engine = tree_hash(a, ("engine",))
    assert only_engine != tree_hash(a)
    (a / "score" / "c.py").write_bytes(b"C = 4\n")
    assert tree_hash(a, ("engine",)) == only_engine


# --- command line ---------------------------------------------------------------

@pytest.mark.parametrize("value", ["0", "-1", "x"])
def test_limit_below_one_is_a_usage_error(value, tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        main_mod.main(["--output-dir", str(tmp_path / "out"), "--limit", value])
    assert e.value.code == 2
    assert "--limit" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_default_output_dir_is_datasets_fm_bench():
    default = main_mod.default_output_dir()
    assert default.parts[-2:] == ("datasets", "fm-bench")
    root = Path(main_mod.__file__).resolve().parents[4]
    if (root / "src" / "fm-bench" / "pyproject.toml").is_file():
        # the adapters repository: the path the run configs read, whatever
        # the working directory is
        assert default == root / "datasets" / "fm-bench"
    else:
        assert not default.is_absolute()


def test_default_output_dir_of_a_shallow_install(monkeypatch):
    # fewer than five parent directories: no repository root to look for
    monkeypatch.setattr(main_mod, "__file__", "/app/fm_bench/main.py")
    assert main_mod.default_output_dir() == Path("datasets") / "fm-bench"


# --- FMBenchAdapter -------------------------------------------------------------

@pytest.mark.parametrize("limit", [0, -1])
def test_adapter_rejects_a_limit_below_one(limit, tmp_path):
    with pytest.raises(AdapterError):
        FMBenchAdapter(tmp_path, limit=limit)


def test_unknown_task_id_writes_nothing(tmp_path):
    out = tmp_path / "out"
    with pytest.raises(AdapterError, match="unknown task ids"):
        FMBenchAdapter(out, task_ids=["no-such-task"]).run()
    assert not out.exists()


def _checkout() -> Path:
    """A checkout whose engine is the one the oracle log was recorded on."""
    root = os.environ.get("FMBENCH_ROOT")
    if not root:
        pytest.skip("set FMBENCH_ROOT to an FM-Bench checkout at the pinned commit")
    path = Path(root).resolve()
    if not adapter_mod.is_checkout(path):
        pytest.skip(f"{path} is not an FM-Bench checkout")
    if tree_hash(path) != adapter_mod.references().get("engine_hash"):
        pytest.skip(f"{path} is not at the engine version of the oracle log")
    return path


def test_generates_the_task(tmp_path):
    root = _checkout()
    out = tmp_path / "datasets"
    written = FMBenchAdapter(out, limit=1, task_ids=[TASK_ID], fmbench_root=root).run()
    task = out / TASK_ID
    assert written == [task]
    for rel in ("task.toml", "instruction.md", "solution/solve.sh", "tests/test.sh",
                "environment/Dockerfile", "environment/docker-compose.yaml",
                "environment/fm.py", "environment/game/game_server.py"):
        assert (task / rel).is_file(), rel

    text = (task / "task.toml").read_text(encoding="utf-8")
    config = tomllib.loads(text)
    # the engine is named by its hash, and no placeholder is left unfilled
    assert tree_hash(root) in text
    assert "{engine_hash}" not in text and "{seed}" not in text
    # while the agent runs it reaches the game sidecar and nothing else
    assert config["agent"]["network_mode"] == "allowlist"
    assert config["agent"]["allowed_hosts"] == ["game"]

    compose = (task / "environment" / "docker-compose.yaml").read_text(encoding="utf-8")
    code = [line for line in compose.splitlines() if not line.lstrip().startswith("#")]
    assert not any(line.strip().startswith("ports:") for line in code)
    assert any(line.strip() == "networks:" for line in code)

    # the engine copied into the sidecar is the checkout's engine
    assert tree_hash(task / "environment" / "game" / "fmbench") == tree_hash(root)


def test_existing_task_needs_overwrite(tmp_path):
    root = _checkout()
    out = tmp_path / "datasets"
    FMBenchAdapter(out, fmbench_root=root).run()
    marker = out / TASK_ID / "stale.txt"
    marker.write_text("x")
    with pytest.raises(AdapterError, match="exists"):
        FMBenchAdapter(out, fmbench_root=root).run()
    assert marker.exists()
    FMBenchAdapter(out, overwrite=True, fmbench_root=root).run()
    assert not marker.exists()
    assert (out / TASK_ID / "task.toml").is_file()
