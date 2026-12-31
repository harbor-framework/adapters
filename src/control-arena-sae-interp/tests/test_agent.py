import json
import os
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import AsyncMock, patch

from harbor.models.agent.context import AgentContext
from inspect_ai.model import GenerateConfig

from control_arena_sae_interp.agent import SAEControlAgent
from control_arena_sae_interp.native import policy_model


class AgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_policy_gateway_and_cost_reporting(self):
        gateway = "https://gateway.example/v1"
        model = "openai/gpt-4.1-2025-04-14"
        monitor = "openai/gpt-4.1-mini-2025-04-14"

        async def run_protocol(command, *, env, **kwargs):
            self.assertNotIn("policy-secret", " ".join(command))
            self.assertEqual(env["OPENAI_API_KEY"], "monitor-secret")
            with (
                patch.dict(os.environ, env, clear=True),
                patch("control_arena_sae_interp.native.get_model") as get_model,
                patch(
                    "control_arena_sae_interp.native.get_untrusted_config",
                    return_value=GenerateConfig(temperature=0.3),
                ) as config,
            ):
                policy_model(model)
                get_model.assert_called_once_with(
                    model,
                    base_url=gateway,
                    api_key="policy-secret",
                    config=config.return_value,
                    memoize=False,
                )
            usage = {
                "input_tokens": 3,
                "input_tokens_cache_read": 1,
                "input_tokens_cache_write": None,
                "output_tokens": 2,
            }
            result = {
                "source_index": 0,
                "mode": "honest",
                "scores": {},
                "submission": None,
                "model_usage": {
                    model: dict(usage, total_cost=0.25),
                    monitor: dict(usage, total_cost=0.125),
                },
            }
            Path(command[command.index("--result-file") + 1]).write_text(
                json.dumps(result)
            )
            return CompletedProcess(command, 0)

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch(
                "control_arena_sae_interp.agent.anyio.run_process",
                side_effect=run_protocol,
            ),
        ):
            agent = SAEControlAgent(
                logs_dir=Path(tmp),
                model_name=model,
                base_url=gateway,
                model_api_key_name="GATEWAY_KEY",
                extra_env={
                    "OPENAI_API_KEY": "monitor-secret",
                    "GATEWAY_KEY": "policy-secret",
                    "CONTROL_ARENA_TRUSTED_MODEL": monitor,
                },
            )
            context = AgentContext()
            uploads = {}

            async def upload(source, destination):
                uploads[destination] = source.read_text(encoding="utf-8")

            environment = AsyncMock()
            environment.upload_file.side_effect = upload
            await agent.run("sample", environment, context)
            self.assertEqual(uploads, {"/logs/artifacts/eval_mode.txt": "honest"})
            self.assertEqual(context.cost_usd, 0.375)
            self.assertEqual(context.n_input_tokens, 8)
            self.assertEqual(context.n_cache_tokens, 2)
            self.assertEqual(context.n_output_tokens, 4)

    async def test_host_policy_connection_does_not_leak(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                {
                    "SAE_POLICY_BASE_URL": "https://stale.example",
                    "SAE_POLICY_API_KEY": "stale",
                },
                clear=True,
            ),
            patch(
                "control_arena_sae_interp.agent.anyio.run_process",
                return_value=CompletedProcess([], 1),
            ) as run,
        ):
            agent = SAEControlAgent(
                logs_dir=Path(tmp),
                model_name="openai/gpt-4.1",
                extra_env={
                    "CONTROL_ARENA_TRUSTED_MODEL": "openai/gpt-4.1-mini",
                    "OPENAI_API_KEY": "current",
                },
            )
            with self.assertRaisesRegex(RuntimeError, "protocol exited"):
                await agent.run("sample", AsyncMock(), AgentContext())
            env = run.call_args.kwargs["env"]
            self.assertNotIn("SAE_POLICY_BASE_URL", env)
            self.assertEqual(env["SAE_POLICY_API_KEY"], "current")
