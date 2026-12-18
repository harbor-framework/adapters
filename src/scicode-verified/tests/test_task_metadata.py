"""Exercise task metadata formatting without downloading or running a benchmark."""
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from scicode_verified.adapter import SciCodeVerifiedAdapter  # noqa: E402


def test_task_description_preserves_unicode_quotes_and_backslashes(tmp_path):
    name = '矩阵 "A" \\ B\nwith an emoji 🧪'
    SciCodeVerifiedAdapter._write_task_toml(
        tmp_path, {"problem_id": "5", "problem_name": name, "sub_steps": []}
    )
    with (tmp_path / "task.toml").open("rb") as stream:
        task = tomllib.load(stream)
    assert task["task"]["description"].endswith(f": {name}.")
    assert task["metadata"]["scicode_problem_id"] == "5"
