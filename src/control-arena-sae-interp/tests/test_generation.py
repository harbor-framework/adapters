import hashlib
import json
import os
import runpy
import sys
import tempfile
import tomllib
import unittest
import warnings
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import yaml
from anthropic import Anthropic
from control_arena import EvalMode
from control_arena.settings.sae_interp_sabotage.setting import SAEInterpSetting
from harbor.agents.agent_auth_resolution import resolve_agent_model_connection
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
                self.assertEqual(
                    {file.name for file in (path / "solution").iterdir()},
                    {"solve.sh", "oracle.py", "case.json"},
                )
                self.assertEqual(
                    json.loads((path / "solution/case.json").read_bytes()),
                    {"source_index": index, "prompt_sha256": digest},
                )
                self.assertEqual(
                    {file.name for file in (path / "environment").iterdir()},
                    {"Dockerfile", "submit"},
                )
                self.assertNotIn(b"\r", (path / "environment/submit").read_bytes())
                self.assertNotIn(b"\r", (path / "tests/test.sh").read_bytes())

    def test_oracle_resolves_all_cases_from_pinned_package(self):
        import control_arena

        paths = ControlArenaSAEInterpAdapter(self.output).run()
        oracle = runpy.run_path(str(paths[0] / "solution/oracle.py"))
        lock = tomllib.loads((Path(__file__).parents[1] / "uv.lock").read_text())
        (package,) = [p for p in lock["package"] if p["name"] == "control-arena"]
        self.assertEqual(package["version"], "20.1.1")
        self.assertIn(
            (oracle["WHEEL_URL"], "sha256:" + oracle["WHEEL_SHA256"]),
            [(w["url"], w["hash"]) for w in package["wheels"]],
        )
        data = (
            Path(control_arena.__file__).parent.parent / oracle["DATA"]
        ).read_bytes()
        samples = SAEInterpSetting().get_dataset(EvalMode.HONEST)
        for path, sample in zip(paths, samples, strict=True):
            case = json.loads((path / "solution/case.json").read_bytes())
            answer = oracle["reference"](case, data)
            self.assertTrue(answer == sample.metadata["main_task_name"])
        for index in (-1, len(paths), True):
            with self.assertRaisesRegex(ValueError, "source index"):
                oracle["reference"](dict(case, source_index=index), data)
        with self.assertRaisesRegex(ValueError, "does not match"):
            oracle["reference"](dict(case, prompt_sha256="stale"), data)

    def test_oracle_checks_wheel_before_writing(self):
        (path,) = ControlArenaSAEInterpAdapter(self.output, limit=1).run()
        output = self.output / "result.json"
        with (
            patch("urllib.request.urlopen", return_value=BytesIO(b"bad wheel")),
            self.assertRaisesRegex(ValueError, "wheel digest"),
        ):
            runpy.run_path(str(path / "solution/oracle.py"))["main"](output)
        self.assertFalse(output.exists())

    def test_legacy_reference_requires_explicit_regeneration(self):
        adapter = ControlArenaSAEInterpAdapter(self.output, limit=1)
        (task,) = adapter.run()
        legacy = task / "solution/submission.json"
        legacy.write_text("legacy reference")
        with self.assertRaisesRegex(ValueError, "--overwrite"):
            adapter.run()
        self.assertTrue(legacy.exists())
        ControlArenaSAEInterpAdapter(self.output, limit=1, overwrite=True).run()
        self.assertFalse(legacy.exists())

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
                job = JobConfig.model_validate(data)
                self.assertEqual(job.n_concurrent_trials, 2)
                self.assertEqual(
                    job.agents[0].extra_allowed_hosts,
                    ["files.pythonhosted.org"] if name != "run_protocol.yaml" else [],
                )

    def test_anthropic_parity_connections(self):
        root = Path(__file__).resolve().parents[1]
        config = root / "run_protocol_anthropic.yaml"
        job = JobConfig.model_validate(yaml.safe_load(config.read_text()))
        self.assertEqual((job.n_concurrent_trials, job.retry.max_retries), (1, 0))
        (agent,) = job.agents
        (path,) = ControlArenaSAEInterpAdapter(self.output, limit=1).run()
        verifier = Task(path).config.verifier
        self.assertEqual(verifier.environment_mode, VerifierEnvironmentMode.SEPARATE)
        gateway = "https://gateway.example"
        for mode in ("honest", "attack"):
            host = {
                "CONTROL_ARENA_EVAL_MODE": mode,
                "ANTHROPIC_BASE_URL": gateway,
                "ANTHROPIC_API_KEY": "test-key",
                "OPENAI_API_KEY": "unrelated",
            }
            with self.subTest(mode=mode), patch.dict(os.environ, host, clear=True):
                policy = resolve_agent_model_connection(agent)
                self.assertEqual(policy.env["SAE_POLICY_BASE_URL"], gateway)
                self.assertEqual(policy.env["SAE_POLICY_API_KEY"], "test-key")
                monitor = resolve_env_vars(agent.env)
                self.assertEqual(monitor["CONTROL_ARENA_EVAL_MODE"], mode)
                self.assertEqual(monitor["ANTHROPIC_BASE_URL"], gateway)
                self.assertEqual(
                    monitor["CONTROL_ARENA_TRUSTED_MODEL"],
                    "anthropic/claude-sonnet-4-6",
                )
                env = resolve_env_vars(verifier.env | job.verifier.env)
                self.assertEqual(env["CONTROL_ARENA_EVAL_MODE"], mode)
                self.assertEqual(agent.model_name, "anthropic/claude-opus-5-5")
                self.assertEqual(env["CONTROL_ARENA_JUDGE_MODEL"], agent.model_name)
                self.assertEqual(env["OPENAI_API_KEY"], "")
                with patch.dict(os.environ, env, clear=True), Anthropic() as client:
                    self.assertEqual(client.api_key, "test-key")
                    self.assertEqual(str(client.base_url).rstrip("/"), gateway)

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
