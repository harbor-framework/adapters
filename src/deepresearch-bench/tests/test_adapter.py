"""Offline unit tests for deepresearch-bench adapter generation and verifier."""

import hashlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ADAPTER_ROOT = Path(__file__).resolve().parents[1]
PKG_ROOT = ADAPTER_ROOT / "src" / "deepresearch_bench"
RUN_TEST_PATH = PKG_ROOT / "task-template" / "tests" / "run_test.py"

sys.path.insert(0, str(ADAPTER_ROOT / "src"))
from deepresearch_bench.adapter import DeepResearchBenchAdapter  # noqa: E402


def _load_run_test():
    spec = importlib.util.spec_from_file_location("drb2_run_test", RUN_TEST_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_fake_response(content: str):
    msg = types.SimpleNamespace(content=content)
    choice = types.SimpleNamespace(message=msg)
    return types.SimpleNamespace(choices=[choice])


class _FakeHTTPResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False


class RunTestUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rt = _load_run_test()

    def test_parse_model_text_fenced_json(self):
        # Upstream's verbatim _try_clean_and_load regex expects one key/value per line.
        text = (
            "Here you go:\n```json\n"
            '{\n  "results": [\n    {\n      "rubric_item": "a",\n      "score": 1\n    }\n  ]\n}\n'
            "```\n"
        )
        parsed, ok = self.rt.parse_model_text(text)
        self.assertTrue(ok)
        self.assertEqual(parsed["results"][0]["rubric_item"], "a")

    def test_parse_model_text_raw_json(self):
        text = '{\n  "results": [\n    {\n      "rubric_item": "b",\n      "score": 0\n    }\n  ]\n}'
        parsed, ok = self.rt.parse_model_text(text)
        self.assertTrue(ok)
        self.assertEqual(parsed["results"][0]["score"], 0)

    def test_parse_model_text_unescaped_inner_key_quotes(self):
        raw = (
            '{\n  "results": [\n    {\n      "rubric_item": "a",\n      "outer"inner": "x"\n    }\n  ]\n}'
        )
        parsed, ok = self.rt.parse_model_text(raw)
        self.assertTrue(ok)
        self.assertEqual(parsed["results"][0]['outer"inner'], "x")

    def test_parse_model_text_invalid_json(self):
        parsed, ok = self.rt.parse_model_text("not json at all")
        self.assertFalse(ok)
        self.assertIsNone(parsed)

    def test_validate_batch_result_cases(self):
        items = ["item-1", "item-2"]
        valid = {"results": [{"rubric_item": "item-1"}, {"rubric_item": "item-2"}]}
        self.assertTrue(self.rt.validate_batch_result(items, valid))
        self.assertFalse(
            self.rt.validate_batch_result(items, {"results": [{"rubric_item": "item-1"}]})
        )
        self.assertFalse(
            self.rt.validate_batch_result(
                items, {"results": [{"rubric_item": "item-1"}, {"rubric_item": "wrong"}]}
            )
        )
        self.assertFalse(self.rt.validate_batch_result(items, ["not-a-dict"]))
        self.assertFalse(self.rt.validate_batch_result(items, {"results": "not-a-list"}))

    def _run_main_with_tmp(self, config: dict, setup_output, judge_mock=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            out_path = root / "output.md"
            reward_path = root / "verifier" / "reward.txt"
            judgment_path = root / "verifier" / "judgment.json"
            cfg_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            setup_output(out_path)

            real_path = self.rt.Path

            def fake_path(arg):
                if arg == "/tests/config.json":
                    return cfg_path
                if arg == "/workspace/output.md":
                    return out_path
                return real_path(arg)

            if judge_mock is None:
                judge_mock = mock.Mock(side_effect=AssertionError("judge must not be called"))

            with (
                mock.patch.object(self.rt, "Path", side_effect=fake_path),
                mock.patch.object(self.rt, "REWARD_PATH", reward_path),
                mock.patch.object(self.rt, "JUDGMENT_PATH", judgment_path),
                mock.patch.object(self.rt, "call_llm_judge", judge_mock),
            ):
                exit_code = 0
                try:
                    self.rt.main()
                except SystemExit as exc:
                    exit_code = exc.code

            reward_text = (
                reward_path.read_text(encoding="utf-8") if reward_path.exists() else None
            )
            judgment_data = (
                json.loads(judgment_path.read_text(encoding="utf-8"))
                if judgment_path.exists()
                else None
            )
            return exit_code, reward_text, judgment_data

    def test_main_missing_output_scores_zero_without_judge(self):
        cfg = {"task": "t", "rubric": {"info_recall": ["x"]}, "blocked": {}}
        code, reward, judgment = self._run_main_with_tmp(cfg, lambda p: None)
        self.assertEqual(code, 0)
        self.assertEqual(reward, "0.0")
        self.assertIsNone(judgment)

    def test_main_directory_output_scores_zero_without_judge(self):
        cfg = {"task": "t", "rubric": {"info_recall": ["x"]}, "blocked": {}}

        def make_dir(p: Path):
            p.mkdir()
            (p / "note").write_text("not a regular report file", encoding="utf-8")

        code, reward, judgment = self._run_main_with_tmp(cfg, make_dir)
        self.assertEqual(code, 0)
        self.assertEqual(reward, "0.0")
        self.assertIsNone(judgment)

    def test_main_empty_and_whitespace_output_score_zero(self):
        cfg = {"task": "t", "rubric": {"info_recall": ["x"]}, "blocked": {}}
        for content in ("", "   \n\t  "):
            code, reward, judgment = self._run_main_with_tmp(
                cfg, lambda p, c=content: p.write_text(c, encoding="utf-8")
            )
            self.assertEqual(code, 0)
            self.assertEqual(reward, "0.0")
            self.assertIsNone(judgment)

    def test_main_judge_error_exits_nonzero_without_reward(self):
        cfg = {"task": "t", "rubric": {"info_recall": ["x"]}, "blocked": {}}
        judge_mock = mock.Mock(side_effect=RuntimeError("API outage"))
        code, reward, judgment = self._run_main_with_tmp(
            cfg,
            lambda p: p.write_text("Valid report content", encoding="utf-8"),
            judge_mock=judge_mock,
        )
        self.assertEqual(code, 1)
        self.assertIsNone(reward)
        self.assertIsNone(judgment)

    def test_main_multibatch_dedup_blocked_and_utf8(self):
        info_items = [f"条目-{i}" for i in range(51)]
        # Include a duplicate rubric item across batches (last wins) and a blocked -1 item.
        analysis_items = ["dup-item", "dup-item", "blocked-item"]
        presentation_items = ["style-item"]
        cfg = {
            "task": "研究任务",
            "rubric": {
                "info_recall": info_items,
                "analysis": analysis_items,
                "presentation": presentation_items,
            },
            "blocked": {"title": "Blocked Source", "urls": ["https://example.com/b"]},
        }

        batches_seen = []

        def fake_judge(_prompt, batch, task, _blocked, paper, _model):
            batches_seen.append(list(batch))
            self.assertEqual(task, "研究任务")
            self.assertIn("中文报告", paper)
            results = []
            for item in batch:
                if item == "blocked-item":
                    score = -1
                elif item == "dup-item":
                    score = 1
                elif item.startswith("条目-"):
                    idx = int(item.split("-")[1])
                    score = 1 if idx < 25 else 0
                else:
                    score = 1
                results.append(
                    {
                        "rubric_item": item,
                        "score": score,
                        "reason": "理由说明",
                        "evidence": "证据句" if score != 0 else "",
                    }
                )
            return results

        code, reward, judgment = self._run_main_with_tmp(
            cfg,
            lambda p: p.write_text("中文报告正文", encoding="utf-8"),
            judge_mock=mock.Mock(side_effect=fake_judge),
        )
        self.assertEqual(code, 0)
        # 55 raw items -> 2 batches (50, 5)
        self.assertEqual([len(b) for b in batches_seen], [50, 5])
        # Unique items: 51 info + 2 analysis (dup collapses) + 1 presentation = 54
        # Ones: 25 info + 1 dup + 1 style = 27; Minus-ones: 1 blocked
        expected_score = 27 / 54
        expected_blocked = 1 / 54
        self.assertEqual(reward, f"{expected_score:.6f}")
        self.assertAlmostEqual(judgment["score"], expected_score, places=6)
        self.assertAlmostEqual(judgment["blocked_rate"], expected_blocked, places=6)
        self.assertEqual(judgment["scores_by_dimension"]["analysis"]["dup-item"]["score"], 1)
        self.assertEqual(
            judgment["scores_by_dimension"]["analysis"]["blocked-item"]["score"], -1
        )
        self.assertEqual(
            judgment["scores_by_dimension"]["info_recall"]["条目-0"]["reason"], "理由说明"
        )

    def test_call_llm_judge_pops_empty_openai_base_urls(self):
        fake_litellm = types.SimpleNamespace(
            completion=mock.Mock(
                return_value=_make_fake_response(
                    "```json\n"
                    '{\n  "results": [\n    {\n'
                    '      "rubric_item": "r1",\n'
                    '      "score": 1,\n'
                    '      "reason": "ok",\n'
                    '      "evidence": "ev"\n'
                    "    }\n  ]\n}\n```"
                )
            )
        )
        env_updates = {
            "GEMINI_API_KEY": "dummy-key",
            "OPENAI_API_BASE": "",
            "OPENAI_BASE_URL": "",
        }
        with (
            mock.patch.dict(os.environ, env_updates, clear=False),
            mock.patch.dict(sys.modules, {"litellm": fake_litellm}),
        ):
            out = self.rt.call_llm_judge(
                self.rt.JUDGE_PROMPT,
                ["r1"],
                "task text",
                {},
                "report text",
                "gemini/gemini-2.5-pro",
            )
            self.assertNotIn("OPENAI_API_BASE", os.environ)
            self.assertNotIn("OPENAI_BASE_URL", os.environ)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["score"], 1)
        fake_litellm.completion.assert_called_once()


class AdapterUnitTests(unittest.TestCase):
    @staticmethod
    def _sample_jsonl_bytes(indices):
        lines = []
        for idx in indices:
            obj = {
                "idx": idx,
                "prompt": f"Research prompt for {idx} (do not view reference).",
                "content": {
                    "task": f"Core task for {idx}",
                    "rubric": {"info_recall": [f"fact-{idx}"], "analysis": [], "presentation": []},
                    "blocked": {"title": f"Blocked {idx}", "urls": []},
                },
            }
            lines.append(json.dumps(obj, ensure_ascii=False))
        return ("\n".join(lines) + "\n").encode("utf-8")

    def test_sanitize_task_id(self):
        self.assertEqual(DeepResearchBenchAdapter.sanitize_task_id("IDX_9"), "idx-9")
        self.assertEqual(DeepResearchBenchAdapter.sanitize_task_id("idx-107"), "idx-107")

    def test_task_ids_before_limit_and_parity_split(self):
        payload = self._sample_jsonl_bytes([1, 9, 16, 63, 80, 107])

        def fake_urlopen(url, timeout=None):
            if url.endswith("tasks_and_rubrics.jsonl"):
                return _FakeHTTPResponse(payload)
            return _FakeHTTPResponse(b"%PDF-1.4 fake")

        with tempfile.TemporaryDirectory() as tmp, mock.patch(
            "urllib.request.urlopen", side_effect=fake_urlopen
        ):
            out_sel = Path(tmp) / "selected"
            DeepResearchBenchAdapter(
                out_sel, task_ids=["idx-16", "idx-9"], limit=1, overwrite=True
            ).run()
            self.assertEqual(sorted(p.name for p in out_sel.iterdir()), ["idx-9"])

            out_par = Path(tmp) / "parity"
            DeepResearchBenchAdapter(out_par, split="parity", overwrite=True).run()
            self.assertEqual(
                sorted(p.name for p in out_par.iterdir()),
                ["idx-107", "idx-16", "idx-63", "idx-80", "idx-9"],
            )

    def test_generated_task_files_and_oracle_token(self):
        payload = self._sample_jsonl_bytes([9])

        def fake_urlopen(url, timeout=None):
            if url.endswith("tasks_and_rubrics.jsonl"):
                return _FakeHTTPResponse(payload)
            return _FakeHTTPResponse(b"%PDF-1.4 fake-report")

        with tempfile.TemporaryDirectory() as tmp, mock.patch(
            "urllib.request.urlopen", side_effect=fake_urlopen
        ):
            out_dir = Path(tmp) / "out"
            DeepResearchBenchAdapter(out_dir, task_ids=["idx-9"], overwrite=True).run()
            task_dir = out_dir / "idx-9"

            instr = (task_dir / "instruction.md").read_text(encoding="utf-8")
            self.assertTrue(instr.startswith("Research prompt for 9 (do not view reference)."))
            self.assertIn("---\n\n## Expected Output\n", instr)
            self.assertIn("`/workspace/output.md`", instr)

            task_toml = (task_dir / "task.toml").read_text(encoding="utf-8")
            self.assertIn('name = "deepresearch/deepresearch-bench__idx-9"', task_toml)
            self.assertIn('MODEL_NAME = "${MODEL_NAME:-gemini/gemini-2.5-pro}"', task_toml)

            cfg = json.loads((task_dir / "tests" / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg["task"], "Core task for 9")
            self.assertEqual(cfg["rubric"]["info_recall"], ["fact-9"])
            self.assertEqual(cfg["blocked"]["title"], "Blocked 9")

            token = (task_dir / "solution" / "oracle_token.txt").read_text(encoding="utf-8")
            self.assertEqual(
                cfg["oracle_token_sha256"],
                hashlib.sha256(token.encode()).hexdigest(),
            )
            self.assertEqual(
                (task_dir / "solution" / "report.pdf").read_bytes(),
                b"%PDF-1.4 fake-report",
            )

    def test_pdf_download_fail_closed_and_known_missing_allowlist(self):
        payload = self._sample_jsonl_bytes([9, 79, 104])

        # Known missing 404s (idx-79, idx-104) warn and skip oracle token.
        def fake_missing_known(url, timeout=None):
            if url.endswith("tasks_and_rubrics.jsonl"):
                return _FakeHTTPResponse(payload)
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

        with tempfile.TemporaryDirectory() as tmp, mock.patch(
            "urllib.request.urlopen", side_effect=fake_missing_known
        ):
            out_dir = Path(tmp) / "known_missing"
            adapter = DeepResearchBenchAdapter(
                out_dir, task_ids=["idx-79", "idx-104"], overwrite=True
            )
            adapter.run()
            self.assertEqual(adapter.missing_reports, ["idx-79", "idx-104"])
            for tid in ("idx-79", "idx-104"):
                cfg = json.loads(
                    (out_dir / tid / "tests" / "config.json").read_text(encoding="utf-8")
                )
                self.assertIsNone(cfg["oracle_token_sha256"])
                self.assertFalse((out_dir / tid / "solution" / "oracle_token.txt").exists())

        # Unexpected 404 on idx-9 raises RuntimeError.
        with tempfile.TemporaryDirectory() as tmp, mock.patch(
            "urllib.request.urlopen", side_effect=fake_missing_known
        ):
            with self.assertRaises(RuntimeError):
                DeepResearchBenchAdapter(
                    Path(tmp) / "bad404", task_ids=["idx-9"], overwrite=True
                ).run()

        # HTTP 500 raises RuntimeError even for idx-79.
        def fake_500(url, timeout=None):
            if url.endswith("tasks_and_rubrics.jsonl"):
                return _FakeHTTPResponse(payload)
            raise urllib.error.HTTPError(url, 500, "Server Error", {}, None)

        with tempfile.TemporaryDirectory() as tmp, mock.patch(
            "urllib.request.urlopen", side_effect=fake_500
        ):
            with self.assertRaises(RuntimeError):
                DeepResearchBenchAdapter(
                    Path(tmp) / "bad500", task_ids=["idx-79"], overwrite=True
                ).run()

        # Network URLError raises RuntimeError.
        def fake_urlerror(url, timeout=None):
            if url.endswith("tasks_and_rubrics.jsonl"):
                return _FakeHTTPResponse(payload)
            raise urllib.error.URLError("connection reset")

        with tempfile.TemporaryDirectory() as tmp, mock.patch(
            "urllib.request.urlopen", side_effect=fake_urlerror
        ):
            with self.assertRaises(RuntimeError):
                DeepResearchBenchAdapter(
                    Path(tmp) / "badnet", task_ids=["idx-9"], overwrite=True
                ).run()


if __name__ == "__main__":
    unittest.main()
