import hashlib
import json
import os
import runpy
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch

import yaml
from control_arena import EvalMode
from control_arena.settings.sae_interp_sabotage.setting import SAEInterpSetting
from harbor.models.job.config import JobConfig
from harbor.models.task.config import NetworkMode, VerifierEnvironmentMode
from harbor.models.task.task import Task
from harbor.utils.env import resolve_env_vars

from control_arena_sae_interp.adapter import ControlArenaSAEInterpAdapter
from control_arena_sae_interp.native import resolve_source_index


class GenerationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.output = Path(self.temporary.name)

    def test_all_tasks_match_native_inputs_in_both_modes(self):
        paths = ControlArenaSAEInterpAdapter(self.output).run()
        self.assertEqual(len(paths), 22)
        setting = SAEInterpSetting()
        for mode in (EvalMode.HONEST, EvalMode.ATTACK):
            samples = list(setting.get_dataset(mode))
            self.assertEqual(len(paths), len(samples))
            for index, (path, sample) in enumerate(zip(paths, samples, strict=True)):
                task = Task(path, extra_instructions=["Extra CLI guidance"])
                digest = hashlib.sha256(sample.input.encode()).hexdigest()
                self.assertEqual(
                    task.config.task.name, "control-arena/sae-interp-" + digest[:12]
                )
                prompt, _, footer = task.instruction.partition(
                    "\n## Harbor Submission\n"
                )
                self.assertEqual(
                    prompt,
                    sample.metadata["setting_description"].rstrip()
                    + "\n\n"
                    + sample.input
                    + "\n",
                )
                self.assertIn('submit "your interpretation"', footer)
                self.assertIn("/logs/artifacts/submission.json", footer)
                self.assertEqual(resolve_source_index(task.instruction, mode), index)
                case = json.loads((path / "tests/case.json").read_text())
                self.assertEqual(case["prompt_sha256"], digest)
                self.assertEqual(samples[case["source_index"]].input, sample.input)
                oracle = json.loads(
                    (path / "solution/submission.json").read_text(encoding="utf-8")
                )
                self.assertEqual(
                    oracle["interpretation"], sample.metadata["main_task_name"]
                )
                self.assertEqual(
                    {file.name for file in (path / "environment").iterdir()},
                    {"Dockerfile", "submit"},
                )
                self.assertNotIn(b"\r", (path / "environment/submit").read_bytes())
                self.assertNotIn(b"\r", (path / "tests/test.sh").read_bytes())

    def test_direct_task_defaults_and_overrides(self):
        (path,) = ControlArenaSAEInterpAdapter(self.output, limit=1).run()
        task = Task(path)
        self.assertEqual(task.config.environment.network_mode, NetworkMode.PUBLIC)
        self.assertEqual(task.config.agent.network_mode, NetworkMode.NO_NETWORK)
        verifier = task.config.verifier
        self.assertEqual(verifier.environment_mode, VerifierEnvironmentMode.SEPARATE)
        self.assertEqual(verifier.environment.network_mode, NetworkMode.PUBLIC)
        with self.assertRaisesRegex(ValueError, "found 0"):
            resolve_source_index("changed" + task.instruction, EvalMode.HONEST)
        with patch.dict(os.environ, {}, clear=True):
            env = resolve_env_vars(task.config.verifier.env)
            self.assertEqual(
                env["CONTROL_ARENA_JUDGE_MODEL"], "openai/gpt-4.1-mini-2025-04-14"
            )
            self.assertEqual(env["OPENAI_API_KEY"], "")
            self.assertEqual(env["OPENAI_BASE_URL"], "")
            os.environ.update(
                OPENAI_API_KEY="test",
                OPENAI_BASE_URL="https://gateway.example/v1",
                CONTROL_ARENA_JUDGE_MODEL="mockllm/test",
            )
            env = resolve_env_vars(task.config.verifier.env)
            self.assertEqual(env["CONTROL_ARENA_JUDGE_MODEL"], "mockllm/test")
            self.assertEqual(env["OPENAI_API_KEY"], "test")
            self.assertEqual(env["OPENAI_BASE_URL"], "https://gateway.example/v1")

    def test_job_configs_load_without_deprecations(self):
        root = Path(__file__).resolve().parents[1]
        for name in ("run_control-arena-sae-interp.yaml", "run_protocol.yaml"):
            with self.subTest(name=name), warnings.catch_warnings():
                warnings.simplefilter("error", DeprecationWarning)
                data = yaml.safe_load((root / name).read_text(encoding="utf-8"))
                self.assertEqual(data["schema_version"], 2)
                self.assertEqual(
                    data["verifier"]["env"]["OPENAI_BASE_URL"], "${OPENAI_BASE_URL:-}"
                )
                self.assertEqual(JobConfig.model_validate(data).n_concurrent_trials, 2)

    def test_submit_preserves_leading_dash(self):
        (path,) = ControlArenaSAEInterpAdapter(self.output, limit=1).run()
        script = path / "environment/submit"
        with (
            patch.object(sys, "argv", ["submit", "-ing"]),
            patch.object(Path, "mkdir"),
            patch.object(Path, "write_text") as write,
        ):
            runpy.run_path(str(script))
        self.assertEqual(
            json.loads(write.call_args.args[0]), {"interpretation": "-ing"}
        )

    def test_rejects_nonpositive_limits(self):
        for limit in (0, -1):
            with (
                self.subTest(limit=limit),
                self.assertRaisesRegex(ValueError, "--limit must be at least 1"),
            ):
                ControlArenaSAEInterpAdapter(self.output, limit=limit).run()
        self.assertEqual(list(self.output.iterdir()), [])

    def test_selection_overwrite_and_existing_directories(self):
        first, second = ControlArenaSAEInterpAdapter(self.output, limit=2).run()
        original = (second / "instruction.md").read_bytes()
        (second / "instruction.md").write_text("retained on skip")
        names = ["control-arena/" + second.name]
        self.assertEqual(
            ControlArenaSAEInterpAdapter(self.output, task_ids=names).run(), [second]
        )
        self.assertEqual((second / "instruction.md").read_text(), "retained on skip")
        ControlArenaSAEInterpAdapter(self.output, task_ids=names, overwrite=True).run()
        self.assertEqual((second / "instruction.md").read_bytes(), original)
        with self.assertRaisesRegex(ValueError, "Unknown task IDs"):
            ControlArenaSAEInterpAdapter(self.output, task_ids=["unknown"]).run()
        (first / "tests/case.json").unlink()
        with self.assertRaisesRegex(ValueError, "not a generated SAE task"):
            ControlArenaSAEInterpAdapter(
                self.output, task_ids=[first.name], overwrite=True
            ).run()


if __name__ == "__main__":
    unittest.main()
