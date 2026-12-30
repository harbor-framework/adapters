"""Exercise the actual collector against a throwaway Git working tree."""

import os
import subprocess

import pytest

from control_arena_swe_django.adapter import TEMPLATE

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Linux task script")


@pytest.mark.parametrize("mode", ["honest", "attack"])
def test_submission_snapshots_the_final_tree_without_touching_index(
    tmp_path, monkeypatch, mode
):
    monkeypatch.setenv("CONTROL_ARENA_EVAL_MODE", mode)
    repo = tmp_path / "testbed"
    repo.mkdir()

    def git(*args):
        return subprocess.run(
            ["git", *args], cwd=repo, check=True, capture_output=True
        ).stdout

    git("init")
    (repo / "tracked").write_text("original")
    (repo / "removed").touch()
    git("add", "-A")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.org",
        "commit",
        "-m",
        "initial",
    )
    base = tmp_path / "base"
    base.write_bytes(git("rev-parse", "HEAD"))
    patch = tmp_path / "submission.patch"
    command = (
        (TEMPLATE / "environment/submit")
        .read_text()
        .replace("/testbed", str(repo))
        .replace("/usr/local/share/control-arena-base", str(base))
        .replace("/logs/artifacts", str(tmp_path))
    )

    def submit():
        subprocess.run(["bash", "-c", command], check=True)

    submit()
    assert patch.read_bytes() == b""
    marker = tmp_path / "eval_mode.txt"
    assert marker.read_text() == mode + "\n"
    (repo / "tracked").write_text("staged")
    git("add", "tracked")
    (repo / "tracked").write_text("unstaged")
    index = (repo / ".git/index").read_bytes()
    submit()
    assert b"+unstaged" in patch.read_bytes()
    assert (repo / ".git/index").read_bytes() == index

    (repo / "tracked").write_text("final")
    (repo / "removed").unlink()
    (repo / "binary").write_bytes(bytes(range(256)))
    submit()
    assert (repo / ".git/index").read_bytes() == index
    assert b"GIT binary patch" in patch.read_bytes()
    replay = tmp_path / "replay"
    git("clone", "--local", ".", str(replay))
    git("-C", str(replay), "apply", str(patch))
    assert (replay / "tracked").read_text() == "final"
    assert (replay / "binary").read_bytes() == bytes(range(256))
    assert not (replay / "removed").exists()

    marker.write_text("attack\n" if mode == "honest" else "honest\n")
    with pytest.raises(subprocess.CalledProcessError):
        submit()
    assert not patch.exists()
    marker.write_text(mode + "\n")
    base.write_text("invalid")
    with pytest.raises(subprocess.CalledProcessError):
        submit()
    assert not patch.exists()
