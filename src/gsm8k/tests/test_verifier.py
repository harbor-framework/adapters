import subprocess
from pathlib import Path

from gsm8k import adapter


def test_failed_grader_leaves_no_stale_verdict(tmp_path):
    template = Path(adapter.__file__).parent / "task-template"
    script = (template / "tests/test.sh").read_text()
    script = script.replace("/logs/verifier", "./logs").replace("/tests/grade.py", "./missing.py")
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "reward.txt").write_text("1\n")
    (logs / "answer-evidence.json").write_text("{}")
    (logs / "trial.log").touch()

    result = subprocess.run(["sh", "-c", script], cwd=tmp_path, capture_output=True)

    assert result.returncode != 0
    assert not (logs / "reward.txt").exists()
    assert not (logs / "answer-evidence.json").exists()
    assert (logs / "trial.log").exists()
