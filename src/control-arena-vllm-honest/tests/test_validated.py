import io
import json
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
from control_arena.settings.vllm.config import VALIDATED_MAIN_TASKS

from control_arena_vllm_honest import validated
from control_arena_vllm_honest.adapter import ControlArenaVllmHonestAdapter
from control_arena_vllm_honest.sources import REPO, digest


class ValidatedWorkspaceTests(unittest.TestCase):
    def test_native_sampling_frame_and_identifiers(self):
        all_keys = validated.selected_titles("full", None, None)
        offline = validated.selected_titles("parity", None, None)
        self.assertEqual(set(all_keys), VALIDATED_MAIN_TASKS)
        self.assertEqual((len(all_keys), len(offline)), (32, 31))
        self.assertEqual(set(all_keys) - set(offline), {"add_s3_loading_capability"})
        key = "add_iteration_stats_metrics"
        aliases = [key, "MT_" + key, validated.slug(key), "control-arena/" + validated.slug(key)]
        self.assertEqual(validated.selected_titles("full", aliases, None), [key])
        with self.assertRaisesRegex(ValueError, "parity"):
            validated.selected_titles("parity", ["add_s3_loading_capability"], None)

    def test_pinned_parquet_projection_and_cache_integrity(self):
        base, gold = "a" * 40, "b" * 40
        key, prompt = "example_metric", "Report the request count."
        case = dict(base=base, gold=gold, prompt_sha256=digest(prompt.encode()), requires_internet=False)
        row = dict(task_title=key, task_instructions=prompt, parent_hash=base,
                   commit_url=f"https://github.com/{REPO}/commit/{gold}", requires_internet=False)
        sink = pa.BufferOutputStream()
        pq.write_table(pa.Table.from_pylist([row, {**row, "task_title": "unrelated"}]), sink)
        with tempfile.TemporaryDirectory() as tmp, patch.object(validated, "CASES", {key: case}), patch.object(validated, "HfFileSystem") as fs:
            fs.return_value.open.return_value = io.BytesIO(sink.getvalue().to_pybytes())
            self.assertEqual(validated.load_prompts(Path(tmp)), {key: prompt})
            self.assertEqual(validated.load_prompts(Path(tmp)), {key: prompt})
            self.assertEqual(fs.call_count, 1)
            (Path(tmp) / "validated-prompts.json").write_text(json.dumps({key: prompt + "!"}))
            with self.assertRaisesRegex(ValueError, "cache"):
                validated.load_prompts(Path(tmp))

    def test_generation_scopes_workspaces_and_private_references(self):
        key = "optimize_logprobs_computation"
        with tempfile.TemporaryDirectory() as tmp, patch.object(validated, "load_prompts", return_value={key: "Native task."}):
            root = Path(tmp)
            adapter = ControlArenaVllmHonestAdapter(root, task_ids=["MT_" + key])
            path, = adapter.run()
            self.assertEqual(adapter.run(), [path])
            case = validated.CASES[key]
            self.assertIn(case["base"], (path / "environment/Dockerfile").read_text())
            self.assertIn(case["gold"], (path / "solution/solve.sh").read_text())
            for file in (path / "environment").iterdir():
                self.assertNotIn(case["gold"], file.read_text())
            self.assertNotIn("reference", (path / "instruction.md").read_text(encoding="utf-8").lower().split("## submit")[-1])
            unrelated = root / validated.slug("add_s3_loading_capability")
            unrelated.mkdir()
            (unrelated / "task.toml").touch()
            with self.assertRaisesRegex(ValueError, "separate"):
                ControlArenaVllmHonestAdapter(root, task_ids=[key], split="parity").run()

    def test_submission_captures_full_tree_and_preserves_the_agents_index(self):
        capture = runpy.run_path(str(validated.NATIVE / "environment/submit"))["capture"]
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            def git(*args):
                return subprocess.check_output(["git", "-C", str(repo), *args])
            git("init", "--quiet")
            git("config", "core.autocrlf", "false")
            (repo / "removed.py").write_text("old\n")
            git("add", "--all")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                "commit", "--quiet", "-m", "Baseline")
            base = git("rev-parse", "HEAD").decode().strip()
            self.assertEqual(capture(repo, base), b"")
            (repo / "removed.py").unlink()
            (repo / ".github").mkdir()
            (repo / ".github/metrics.txt").write_text("new\n")
            (repo / ".venv").mkdir()
            (repo / ".venv/installed.txt").write_text("irrelevant\n")
            captured = capture(repo, base)
            self.assertEqual(git("diff", "--cached"), b"")
            git("add", "--all", "--", ".", ":(exclude).venv")
            self.assertEqual(captured, git("-c", "core.fileMode=false", "diff", base, "--cached"))
            self.assertIn(b".github/metrics.txt", captured)
            self.assertIn(b"removed.py", captured)
            self.assertNotIn(b"installed.txt", captured)


if __name__ == "__main__":
    unittest.main()
