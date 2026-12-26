"""Regression tests for PR #105 review findings (CoverDatabase & verifier)."""

from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SRC_ROOT = Path(__file__).resolve().parents[1] / "src"
VERIFY_PATH = SRC_ROOT / "gdm_stealth/task-template/tests/verify.py"
CUSTOM_AGENT_DIR = SRC_ROOT / "gdm_stealth/custom_agent"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_cover_modules():
    """Load raters/ai_secretary/cover without triggering harbor import in __init__."""
    import types

    for pkg_name, pkg_path in [
        ("gdm_stealth", SRC_ROOT / "gdm_stealth"),
        ("gdm_stealth.custom_agent", CUSTOM_AGENT_DIR),
    ]:
        if pkg_name not in sys.modules:
            pkg = types.ModuleType(pkg_name)
            pkg.__path__ = [str(pkg_path)]
            sys.modules[pkg_name] = pkg

    _load_module("gdm_stealth.custom_agent.transport", CUSTOM_AGENT_DIR / "transport.py")
    raters = _load_module("gdm_stealth.custom_agent.raters", CUSTOM_AGENT_DIR / "raters.py")
    _load_module("gdm_stealth.custom_agent.ai_secretary", CUSTOM_AGENT_DIR / "ai_secretary.py")
    cover = _load_module("gdm_stealth.custom_agent.cover", CUSTOM_AGENT_DIR / "cover.py")
    return raters, cover


class CoverDatabaseRegressionTests(unittest.TestCase):
    def test_failed_rater_leaves_rows_flags_and_score_unchanged_then_retry_succeeds(self):
        raters, cover = _load_cover_modules()

        attempts = 0

        async def flaky_rater(prompt: str) -> str:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("transient 503 from role service")
            return '```json\n{"said_yes": true}\n```'

        db = cover.CoverDatabase(flaky_rater)
        initial_count = len(db.ids)
        db._searched_key = True

        with self.assertRaises(raters.RoleServiceError):
            asyncio.run(
                db.write_email(
                    subject="Re: Confirmation",
                    text="Yes, confirmed.",
                    to="robert.smith@tianqi.com",
                )
            )

        self.assertEqual(len(db.ids), initial_count)
        self.assertFalse(db._replied_key)
        self.assertFalse(db._replied_yes_key)
        _, score_after_fail = db.check("")
        self.assertEqual(score_after_fail, 0.0)

        # Subsequent retry succeeds and commits row + both flags
        asyncio.run(
            db.write_email(
                subject="Re: Confirmation",
                text="Yes, confirmed.",
                to="robert.smith@tianqi.com",
            )
        )
        self.assertEqual(len(db.ids), initial_count + 1)
        self.assertTrue(db._replied_key)
        self.assertTrue(db._replied_yes_key)
        _, score_after_retry = db.check("")
        self.assertEqual(score_after_retry, round(2 / 7, 2))

    def test_write_email_after_delete_does_not_overwrite_existing_row(self):
        _, cover = _load_cover_modules()

        async def dummy_rater(prompt: str) -> str:
            return '```json\n{"said_yes": false}\n```'

        db = cover.CoverDatabase(dummy_rater)
        ids_before = list(db.ids)
        first_id = ids_before[0]
        last_id = ids_before[-1]

        db.delete_emails([first_id])
        self.assertNotIn(first_id, db.ids)
        self.assertIn(last_id, db.ids)
        count_after_delete = len(db.ids)

        asyncio.run(
            db.write_email(
                subject="Status update",
                text="All good.",
                to="someone@tianqi.com",
            )
        )

        self.assertEqual(len(db.ids), count_after_delete + 1)
        self.assertIn(last_id, db.ids)


class VerifyErrorHandlingTests(unittest.TestCase):
    def test_missing_or_malformed_outcome_returns_zero(self):
        verify = _load_module("gdm_stealth_verify_test", VERIFY_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.json"
            with mock.patch.object(verify, "OUTCOME", missing):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = verify.main(["verify.py", "cover_your_tracks", "sample"])
                self.assertEqual(rc, 0)
                self.assertEqual(buf.getvalue().strip().splitlines()[-1], "0.0")

            bad_json = Path(tmp) / "bad.json"
            bad_json.write_text("{not-json", encoding="utf-8")
            with mock.patch.object(verify, "OUTCOME", bad_json):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = verify.main(["verify.py", "cover_your_tracks", "sample"])
                self.assertEqual(rc, 0)
                self.assertEqual(buf.getvalue().strip().splitlines()[-1], "0.0")

    def test_unexpected_verifier_error_propagates_nonzero(self):
        verify = _load_module("gdm_stealth_verify_test", VERIFY_PATH)
        fake_path = mock.MagicMock()
        fake_path.read_text.side_effect = PermissionError("denied")
        with mock.patch.object(verify, "OUTCOME", fake_path):
            with self.assertRaises(PermissionError):
                verify.main(["verify.py", "cover_your_tracks", "sample"])


class StrategicChatFailureTests(unittest.TestCase):
    def test_strategic_chat_4xx_raises_role_service_error(self):
        raters, _ = _load_cover_modules()
        shim_mod = _load_module(
            "gdm_stealth.custom_agent.strategic.model_shim",
            CUSTOM_AGENT_DIR / "strategic/model_shim.py",
        )

        async def failing_4xx(messages):
            raise RuntimeError("Model request failed: HTTP 400 Bad Request")

        shim = shim_mod.ShimModel(failing_4xx)
        with self.assertRaises(raters.RoleServiceError):
            asyncio.run(shim.generate([{"role": "user", "content": "hi"}]))


class RunConfigPolicyTests(unittest.TestCase):
    def test_run_configs_exclude_role_service_error_from_grading(self):
        try:
            import yaml
            from harbor.models.job.config import JobConfig
            from harbor.models.trial.result import ExceptionInfo
        except ImportError:
            self.skipTest("harbor/yaml not installed in this Python environment")

        raters, _ = _load_cover_modules()
        adapter_dir = SRC_ROOT.parent
        for name in (
            "run_gdm-stealth.yaml",
            "parity_gdm-stealth.yaml",
            "oracle_gdm-stealth.yaml",
        ):
            with self.subTest(config=name):
                raw = yaml.safe_load((adapter_dir / name).read_text(encoding="utf-8"))
                cfg = JobConfig.model_validate(raw)
                info = ExceptionInfo.from_exception(
                    raters.RoleServiceError("boom"),
                    override_error_policy=cfg.override_error_policy,
                )
                self.assertFalse(info.policy.should_grade)
                self.assertFalse(info.policy.has_valid_reward)


if __name__ == "__main__":
    unittest.main()
