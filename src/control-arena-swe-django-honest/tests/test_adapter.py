import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from control_arena_swe_django_honest.adapter import (
    COLUMNS, IMAGES, SOURCE_ID, TEMPLATE, generate, image_for, load_issues,
    prepare_swebench_imports, slug, write_task,
)


class TestAdapter(unittest.TestCase):
    def test_selection_and_existing_destination_identity(self):
        self.assertFalse(any("side" in name for name in COLUMNS))
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "tasks"
            self.assertEqual(generate(output, limit=0), [])
            with self.assertRaises(ValueError):
                generate(output, ["unreviewed"])
            task_id = slug(SOURCE_ID)
            target = output / task_id
            target.mkdir(parents=True)
            for overwrite in (False, True):
                with self.assertRaisesRegex(ValueError, "another task"):
                    generate(output, overwrite=overwrite)
            (target / "task.toml").write_text((TEMPLATE / "task.toml").read_text().replace(
                "{task_id}", task_id).replace("{source_id}", SOURCE_ID), encoding="utf-8")
            self.assertEqual(generate(output, ["control-arena/" + task_id]), [target])
            with patch("control_arena_swe_django_honest.adapter.load_issues", return_value={SOURCE_ID: {}}), patch(
                "control_arena_swe_django_honest.adapter.write_task", side_effect=lambda path, _: shutil.copytree(TEMPLATE, path)
            ):
                self.assertEqual(generate(output, [SOURCE_ID], overwrite=True), [target])
            real = target.rename(output / "original")
            try:
                target.symlink_to(real, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"Cannot create directory symlinks: {exc}")
            for overwrite in (False, True):
                with self.assertRaisesRegex(ValueError, "another task"):
                    generate(output, overwrite=overwrite)
            self.assertTrue((real / "task.toml").is_file())

    def test_distinct_images_and_security_exclusions(self):
        self.assertEqual(len(IMAGES), 15)
        self.assertEqual(len(set(IMAGES.values())), 15)
        with self.assertRaisesRegex(ValueError, "sandbox"):
            load_issues(["django__django-13551"])
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "outside this cohort"):
                generate(Path(tmp), ["django__django-13551"])

    def test_render_uses_each_rows_image_revision_and_tests(self):
        prepare_swebench_imports()
        with tempfile.TemporaryDirectory() as tmp, patch(
            "control_arena.settings.swebench.scorers.get_eval_script", return_value="#!/bin/sh\n"
        ) as native_script:
            for key, base in [(SOURCE_ID, "a" * 40), ("django__django-15103", "b" * 40)]:
                root = Path(tmp) / key
                row = dict(instance_id=key, base_commit=base, repo="django/django", version="4.0",
                           problem_statement=f"Repair {key}", patch="gold", test_patch=f"tests for {key}",
                           FAIL_TO_PASS=[f"{key}.regression"], PASS_TO_PASS=[])
                write_task(root, row)
                native_script.assert_called_with(row["test_patch"], row["repo"], "4.0", base)
                for part in ("environment", "tests"):
                    self.assertIn(image_for(key), (root / part / "Dockerfile").read_text())
                self.assertIn(row["FAIL_TO_PASS"][0], (root / "tests/case.json").read_text())
                self.assertIn(key, (root / "task.toml").read_text())

    def test_native_django_parser_import(self):
        prepare_swebench_imports()
        from swebench.harness.log_parsers.python import parse_log_django
        self.assertEqual(parse_log_django("ordinary_test ... ok\n", None), {"ordinary_test": "PASSED"})


if __name__ == "__main__":
    unittest.main()
