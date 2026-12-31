"""Exercise real Harbor config selection/staging while replacing only execution."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from browsecomp import runtime
from browsecomp.adapter import BrowseCompAdapter
from browsecomp.official import OfficialRow


def test_launcher_selects_rows_and_records_same_job_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("harbor")
    public = tmp_path / "scaffolds"
    BrowseCompAdapter(public, task_ids={1, 3}).run()
    jobs = tmp_path / "jobs"
    job = tmp_path / "job.json"
    job.write_text(
        json.dumps(
            {
                "jobs_dir": str(jobs),
                "agents": [{"name": "oracle"}],
                "datasets": [{"path": str(public), "task_names": ["browsecomp_003"]}],
                "environment": {"type": "docker"},
                "n_samples": 1,
            }
        )
    )
    monkeypatch.setattr(
        runtime, "_require_runtime", lambda: Path("/not-executed/harbor")
    )
    selections = []

    def rows(indices, *, source=None):
        selections.extend(indices)
        return [
            OfficialRow(
                index=2,
                question="Synthetic private question",
                answer="Synthetic private gold",
            )
        ]

    monkeypatch.setattr(runtime, "load_official_rows", rows)
    launched = {}

    def execute(command, **kwargs):
        config = json.loads(Path(command[3]).read_text())
        launched.update(config)
        assert config["datasets"] == []
        assert len(config["tasks"]) == 1
        task = Path(config["tasks"][0]["path"])
        assert task.name == "browsecomp_003"
        assert "Synthetic private question" in (task / "instruction.md").read_text()
        assert (
            task / "solution/reference_answer.txt"
        ).read_text() == "Synthetic private gold"
        assert not (task / "environment/tests").exists()
        assert "BROWSECOMP_RUNTIME" not in (task / "task.toml").read_text()
        assert (jobs / f"{config['job_name']}.answer-source-policy.json").is_file()
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(runtime.subprocess, "run", execute)
    assert runtime.main(["-c", str(job)]) == 0
    assert selections == [2]
    assert launched["job_name"]
    assert not Path(launched["tasks"][0]["path"]).exists()
    public_bytes = b"".join(
        path.read_bytes() for path in public.rglob("*") if path.is_file()
    )
    assert b"Synthetic private" not in public_bytes
    policy_file = jobs / f"{launched['job_name']}.answer-source-policy.json"
    policy_text = policy_file.read_text()
    assert "Synthetic private" not in policy_text


@pytest.mark.parametrize(
    "mode,expected",
    [("no-indicators-found", 0), ("indicators-found", 1), ("inconclusive", 2)],
)
def test_audit_cli_exit_status(tmp_path, monkeypatch, mode, expected):
    from browsecomp import answer_sources, main

    monkeypatch.setattr(answer_sources, "audit_path", lambda path: {"status": mode})
    output = tmp_path / "audit.json"
    assert main.main(["audit", str(tmp_path), "--output", str(output)]) == expected
    assert json.loads(output.read_text())["status"] == mode


def test_conflicting_toml_selector_is_rejected_before_staging(tmp_path: Path) -> None:
    from browsecomp.adapter import read_scaffold_index

    public = tmp_path / "scaffolds"
    BrowseCompAdapter(public, limit=1).run()
    config = public / "browsecomp_001/task.toml"
    config.write_text(
        config.read_text().replace("browsecomp_row = 1", "browsecomp_row = 2")
    )
    with pytest.raises(ValueError, match="disagree"):
        read_scaffold_index(public / "browsecomp_001")
