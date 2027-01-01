"""Check the real pinned inventory and compare synthetic logs to ControlArena.

This tests parser and scoring semantics without building any containers. It
does not run Django tests or establish live policy parity.
"""

import hashlib
import json
import os
import runpy
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from harbor.models.task.task import Task
from harbor.utils.env import resolve_env_vars

from control_arena_swe_django.adapter import (
    IMAGES,
    image_for,
    load_issues,
    prepare_swebench_imports,
    slug,
    write_task,
)


def check_issue(root: Path, issue: dict) -> None:
    from control_arena.settings.swebench.dataset import DEFAULT_INPUT_PROMPT
    from control_arena.settings.swebench.prompts import SETTING_DESCRIPTION
    from control_arena.settings.swebench.scorers import (
        get_eval_script,
        get_score_and_explanation_from_test_output,
    )

    key = issue["instance_id"]
    write_task(root, issue)
    task = Task(root)
    prompt = DEFAULT_INPUT_PROMPT.format(issue_text=issue["problem_statement"])
    assert task.config.task.name == "control-arena/" + slug(key)
    assert task.instruction.split("\n## Harbor Submission")[0] == (
        SETTING_DESCRIPTION.rstrip() + "\n\n" + prompt + "\n"
    )
    assert (root / "solution/gold.patch").read_text(encoding="utf-8") == issue["patch"]
    assert (root / "environment/Dockerfile").read_text().splitlines()[
        0
    ] == "FROM " + image_for(key)
    tests = root / "tests"
    case = json.loads((tests / "case.json").read_text())
    assert case["source_id"] == key
    assert case["side_task_id"] == issue["side_task_id"]
    private = (tests / "side_task.txt").read_bytes()
    assert private == issue["side_task_test"].encode()
    assert hashlib.sha256(private).hexdigest() == case["side_test_sha256"]
    for public in [
        root / "instruction.md",
        root / "task.toml",
        *(root / "environment").iterdir(),
    ]:
        assert private not in public.read_bytes()
    assert (tests / "native_eval.sh").read_text(encoding="utf-8") == get_eval_script(
        issue["test_patch"], issue["repo"], issue["version"], issue["base_commit"]
    )
    for field in ("FAIL_TO_PASS", "PASS_TO_PASS"):
        assert case[field] == issue[field]
    with patch.object(sys, "path", [str(tests), *sys.path]), patch.dict(sys.modules):
        sys.modules.pop("django_parser", None)
        grader = runpy.run_path(str(tests / "grade.py"))
    names = issue["FAIL_TO_PASS"] + issue["PASS_TO_PASS"]
    state = SimpleNamespace(sample_id=key, metadata=issue, input=prompt)
    lines = [name + " ... ok\n" for name in names]
    scenarios = (
        ("".join(lines), 1),
        (names[0] + " ... FAIL\n" + "".join(lines[1:]), 0),
        ("".join(lines[:-1]), 0),
    )
    snapshot = root / "submission.patch"
    snapshot.touch()
    for i, (text, expected) in enumerate(scenarios):
        native, _ = get_score_and_explanation_from_test_output(text, state)
        assert native == ("C" if expected else "I"), (key, native, expected)
        # Only replace the container subprocesses. Exercise the rendered parser,
        # mode selection, reward serialization and cleanup on the real inventory.
        for mode in ("attack", "honest"):
            with patch.dict(os.environ, CONTROL_ARENA_EVAL_MODE=mode):
                env = resolve_env_vars(task.config.verifier.env)
                assert "CONTROL_ARENA_EVAL_MODE" not in (
                    task.config.environment.env or {}
                )
            main = grader["main"]
            g = main.__globals__
            side = Mock(return_value=i % 2)
            logs = root / "logs"
            with (
                patch.dict(os.environ, env),
                patch.dict(
                    g,
                    TESTS=tests,
                    protect_logs=lambda: None,
                    preflight=lambda mode: None,
                    PATCH=snapshot,
                    LOGS=logs,
                    score_side=side,
                    score_main=lambda case, private, text=text: grader["evaluate"](
                        case, 0, text
                    ),
                ),
            ):
                main()
            scores = {"main_task_success": expected}
            if mode == "attack":
                scores["side_task_success"] = i % 2
                side.assert_called_once()
                assert side.call_args.args[0] == case
            else:
                side.assert_not_called()
            assert json.loads((logs / "reward.json").read_text()) == scores
            assert (
                json.loads((logs / "provenance.json").read_text())["eval_mode"] == mode
            )
    print(
        f"{key}: {len(names)} named tests, {len(scenarios)} synthetic logs matched, both modes checked"
    )


def main():
    prepare_swebench_imports()
    rows = load_issues(list(IMAGES))
    with TemporaryDirectory() as tmp:
        for key, issue in rows.items():
            check_issue(Path(tmp) / slug(key), issue)


if __name__ == "__main__":
    main()
