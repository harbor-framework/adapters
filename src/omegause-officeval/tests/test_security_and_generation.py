"""Self-contained regression tests for OfficeVal output sanitization, network policy, and revision pinning."""

import importlib.util
import os
import subprocess
import sys
import tempfile
import tomllib
import types
import unittest
from pathlib import Path

ADAPTER_ROOT = Path(__file__).resolve().parents[1]
PKG_SRC = ADAPTER_ROOT / "src"
sys.path.insert(0, str(PKG_SRC))

from omegause_officeval.adapter import CORRECTED_REVISION, REVISION  # noqa: E402
from omegause_officeval.generation import TEMPLATE, checkout  # noqa: E402


def _load_grade_with_mock_core():
    core_pkg = types.ModuleType("core")
    cfg_mod = types.ModuleType("core.config")
    cfg_mod.COM_REQUIRED_VERIFIER_IDS = {"001"}
    val_issue_mod = types.ModuleType("core.validation_issue")

    class _Severity:
        FATAL = "FATAL"
        WARNING = "WARNING"

    class _Issue:
        def __init__(self, severity, code, message):
            self.severity = severity
            self.code = code
            self.message = message

    val_issue_mod.Severity = _Severity
    doc_val_mod = types.ModuleType("core.document_validator")

    def _check_one_dir(number, dir_path: Path):
        items = list(dir_path.iterdir())
        if not items:
            return [_Issue(_Severity.WARNING, "DIR_EMPTY", "empty output directory")]
        issues = []
        valid = False
        for it in items:
            if it.is_dir():
                issues.append(_Issue(_Severity.WARNING, "UNEXPECTED_SUBDIR", f"unexpected subdir: {it.name}"))
            elif it.is_file() and it.suffix.lower() in {".docx", ".xlsx", ".pptx", ".pdf"}:
                valid = True
        if not valid:
            issues.append(_Issue(_Severity.WARNING, "NO_VALID_DOC", "no valid document"))
        return issues

    doc_val_mod._check_one_dir = _check_one_dir
    res_store_mod = types.ModuleType("core.result_store")
    res_store_mod.build_system_result = lambda num, raw, status, err, elapsed, started: {
        "status": status,
        "dim1_pass": raw.get("dim1_pass", True),
        "total_score": raw.get("total_score", 10),
        "max_score": raw.get("max_score", 10),
    }
    worker_mod = types.ModuleType("core.worker")
    observed_eval_dirs: list[tuple[Path, list[str]]] = []

    def _run_verifier(number, verifier_path, eval_dir: Path, started, com_enabled=False):
        entries = sorted(p.name for p in eval_dir.iterdir())
        subdirs = [p.name for p in eval_dir.iterdir() if p.is_dir() or p.is_symlink()]
        observed_eval_dirs.append((eval_dir, entries))
        return {
            "status": "ok",
            "dim1_pass": not subdirs,
            "total_score": 10,
            "max_score": 10,
            "evaluated_entries": entries,
            "parent_dir": str(eval_dir.parent),
        }

    worker_mod.run_verifier = _run_verifier
    core_pkg.config = cfg_mod

    saved = {
        k: sys.modules.get(k)
        for k in (
            "core",
            "core.config",
            "core.validation_issue",
            "core.document_validator",
            "core.result_store",
            "core.worker",
        )
    }
    sys.modules.update(
        {
            "core": core_pkg,
            "core.config": cfg_mod,
            "core.validation_issue": val_issue_mod,
            "core.document_validator": doc_val_mod,
            "core.result_store": res_store_mod,
            "core.worker": worker_mod,
        }
    )
    try:
        spec = importlib.util.spec_from_file_location("ov_grade_test", TEMPLATE / "tests" / "grade.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod, observed_eval_dirs
    finally:
        for k, prev in saved.items():
            if prev is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = prev


class OfficeValSecurityAndGenerationTests(unittest.TestCase):
    def test_task_toml_enforces_allowlist_no_network_verifier_and_1800s_timeout(self):
        cfg = tomllib.loads((TEMPLATE / "task.toml").read_text(encoding="utf-8"))
        self.assertEqual(cfg["agent"]["timeout_sec"], 1800)
        self.assertEqual(cfg["agent"]["network_mode"], "allowlist")
        for blocked in ("github.com", "huggingface.co", "pypi.org"):
            self.assertNotIn(blocked, cfg["agent"]["allowed_hosts"])
        self.assertEqual(cfg["verifier"]["environment_mode"], "separate")
        self.assertEqual(cfg["verifier"]["network_mode"], "no-network")
        self.assertNotIn("network_mode", cfg["environment"])

    def test_checkout_accepts_default_and_merged_upstream_fix_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Tester"], check=True)
            (repo / "README.md").write_text("x\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
            bogus_sha = subprocess.check_output(
                ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True
            ).strip()

            with self.assertRaises(ValueError):
                checkout(
                    "https://example.invalid/repo.git",
                    REVISION,
                    Path(tmp) / "cache",
                    repo,
                    allowed_revisions=(REVISION, CORRECTED_REVISION),
                )

            _, actual = checkout(
                "https://example.invalid/repo.git",
                REVISION,
                Path(tmp) / "cache",
                repo,
                allowed_revisions=(REVISION, CORRECTED_REVISION, bogus_sha),
            )
            self.assertEqual(actual, bogus_sha)

    def test_grade_rejects_symlinks_and_baseline_spoofing_subdirs_and_stages_flat_copy(self):
        grade_mod, observed = _load_grade_with_mock_core()
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "workspace"
            input_dir = workspace / "input"
            out_dir = workspace / "output"
            input_dir.mkdir(parents=True)
            out_dir.mkdir(parents=True)
            secret_doc = input_dir / "01_baseline.docx"
            secret_doc.write_bytes(b"PK\x03\x04baseline")

            # 1. Symlink inside output must fail dim1_pass
            os.symlink(secret_doc, out_dir / "01_answer.docx")
            res_sym = grade_mod.score("033", out_dir, "linux")
            self.assertFalse(res_sym["dim1_pass"])
            (out_dir / "01_answer.docx").unlink()

            # 2. Baseline-spoofing subdirectory (`output/input/01_copy.docx` or `output/输入文件/...`) must fail dim1_pass
            (out_dir / "01_answer.docx").write_bytes(b"PK\x03\x04deliverable")
            for bad_sub in ("input", "输入文件", "交付前", "baseline"):
                sub_path = out_dir / bad_sub
                sub_path.mkdir()
                (sub_path / "01_copy.docx").write_bytes(b"PK\x03\x04spoofed")
                res_sub = grade_mod.score("033", out_dir, "linux")
                self.assertFalse(res_sub["dim1_pass"], f"Expected gate failure for subdir {bad_sub}")
                (sub_path / "01_copy.docx").unlink()
                sub_path.rmdir()
            self.assertEqual(len(observed), 0)

            # 3. Valid top-level regular deliverable evaluates in a sanitized sibling directory under workspace
            res_clean = grade_mod.score("033", out_dir, "linux")
            self.assertEqual(res_clean["status"], "ok")
            self.assertTrue(res_clean["dim1_pass"])
            self.assertEqual(res_clean["evaluated_entries"], ["01_answer.docx"])
            self.assertEqual(res_clean["parent_dir"], str(workspace))
            self.assertNotEqual(str(observed[0][0]), str(out_dir))


if __name__ == "__main__":
    unittest.main()
