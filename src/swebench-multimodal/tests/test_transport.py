import json
import shutil
import subprocess

import pytest

from swebench_multimodal.adapter import SWEBenchMultimodalAdapter


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


@pytest.fixture
def prepared(tmp_path):
    image = tmp_path / "image"
    image.mkdir()
    git(image, "init")
    (image / "value.txt").write_text("base\n")
    (image / ".gitignore").write_text("node_modules/\n")
    git(image, "add", ".")
    git(image, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.org",
        "commit", "-m", "fixture")
    base = git(image, "rev-parse", "HEAD")
    (image / "value.txt").write_text("image build version\n")
    (image / "build-stamp.txt").write_text("generated during image build\n")
    (image / "problem_assets").mkdir()
    (image / "problem_assets" / "screen.txt").write_text("illustration\n")

    task_source = tmp_path / "source" / "example"
    task_source.mkdir(parents=True)
    (task_source / "task.yaml").write_text(json.dumps({
        "instance_id": "Example__ordinary-123",
        "base_commit": base,
        "repo": "example/ordinary",
        "split": "test",
        "image": "swebench/sweb.eval.x86_64.example:latest",
        "version": "5.6",
        "eval_type": "pass_and_fail",
        "log_parser": "parse_log_lighthouse",
    }))
    (task_source / "problem_statement.md").write_text("Edit the value.")
    (task_source / "gold.patch").write_text("")
    (task_source / "tests.json").write_text(json.dumps(
        {"FAIL_TO_PASS": ["regression.js"], "PASS_TO_PASS": []}
    ))
    (task_source / "eval.sh").write_text(
        "set -x\n: '>>>>> Start Test Output'\n"
        "if grep -qx 'chosen new value' value.txt; then\n"
        "  echo 'PASS regression.js'\nelse\n"
        "  echo 'FAIL regression.js'\nfi\n: '>>>>> End Test Output'\n"
    )
    task = SWEBenchMultimodalAdapter(
        tmp_path / "tasks", source_dir=task_source.parent
    ).generate_task("Example__ordinary-123")
    helper = task / "environment" / "snapshot-and-collect.sh"
    state = tmp_path / "state"
    patch = tmp_path / "artifact" / "model.patch"
    subprocess.run(["bash", str(helper), "freeze", str(image), str(state), base], check=True)
    verifier = tmp_path / "verifier"
    shutil.copytree(image, verifier)
    return task, helper, state, base, patch, image, verifier


def collect(helper, image, state, base, patch):
    subprocess.run(
        ["bash", str(helper), "collect", str(image), str(state), base, str(patch)],
        check=True,
    )


def run_verifier(task, helper, state, patch, verifier, tmp_path):
    tests = task / "tests"
    logs = tmp_path / "logs"
    # Bind virtual image paths to temporary fixture paths; no containers or network.
    script = (tests / "test.sh").read_text()
    for original, actual in {
        "/usr/local/libexec/harbor-snapshot-and-collect.sh": helper,
        "/usr/local/share/harbor-image-baseline": state,
        "/logs/verifier": logs,
        "/testbed": verifier,
        "/tests": tests,
    }.items():
        script = script.replace(original, str(actual))
    application = tests / "apply_submission.py"
    application.write_text(application.read_text().replace(
        "/tmp/harbor-submission/model.patch", str(patch)
    ).replace("/testbed", str(verifier)).replace("/logs/verifier", str(logs)))
    result = subprocess.run(["bash", "-c", script], text=True, capture_output=True)
    return result, logs


def test_transport_unchanged_and_delta(prepared, tmp_path):
    task, helper, state, base, patch, image, verifier = prepared
    config = (task / "task.toml").read_text()
    dockerfile = (task / "environment" / "Dockerfile").read_text()
    assert f"freeze /testbed /usr/local/share/harbor-image-baseline {base}" in dockerfile
    assert f"collect /testbed /usr/local/share/harbor-image-baseline {base}" in config

    collect(helper, image, state, base, patch)
    assert patch.read_bytes() == b""

    (image / "value.txt").write_text("chosen new value\n")
    (image / "new-note.txt").write_text("additional file\n")
    collect(helper, image, state, base, patch)
    diff = patch.read_text()
    assert "build-stamp.txt" not in diff and "problem_assets" not in diff
    assert "image build version" in diff and "chosen new value" in diff
    result, logs = run_verifier(task, helper, state, patch, verifier, tmp_path)
    assert result.returncode == 0, result.stderr
    assert (verifier / "value.txt").read_text() == "chosen new value\n"
    assert (verifier / "new-note.txt").read_text() == "additional file\n"
    assert (logs / "reward.txt").read_text() == "1\n"


def test_baseline_drift_invalidates_without_reward(prepared, tmp_path):
    task, helper, state, base, patch, image, verifier = prepared
    collect(helper, image, state, base, patch)
    (verifier / "build-stamp.txt").write_text("inconsistent image\n")
    result, logs = run_verifier(task, helper, state, patch, verifier, tmp_path)
    assert result.returncode != 0
    assert not (logs / "reward.txt").exists()
    assert not (logs / "test_output.log").exists()



def test_empty_delta_reaches_grading(prepared, tmp_path):
    task, helper, state, base, patch, image, verifier = prepared
    collect(helper, image, state, base, patch)
    assert patch.read_bytes() == b""
    result, logs = run_verifier(task, helper, state, patch, verifier, tmp_path)
    assert result.returncode == 0, result.stderr
    report = json.loads((logs / "report.json").read_text())
    assert report["valid_test_output"] and not report["resolved"]
    assert (logs / "reward.txt").read_text() == "0\n"


def test_checkout_root_and_empty_source(tmp_path):
    checkout = tmp_path / "upstream"
    task = checkout / "tasks" / "example"
    task.mkdir(parents=True)
    (task / "task.yaml").write_text(json.dumps({
        "instance_id": "Example__ordinary-123",
        "split": "test",
    }))
    adapter = SWEBenchMultimodalAdapter(
        source_dir=checkout, output_dir=tmp_path / "output",
    )
    assert adapter._selected_task_ids() == ["Example__ordinary-123"]
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="No upstream task manifests"):
        SWEBenchMultimodalAdapter(source_dir=empty, output_dir=tmp_path / "output")
