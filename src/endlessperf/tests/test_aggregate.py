import os
import unittest
from unittest.mock import patch

from harbor.metrics.uv_script import UvScript

from endlessperf.aggregate import aggregate


class AggregateTests(unittest.TestCase):
    def test_filtered_trials_leave_missing_counts(self):
        row = {"reward": 1, "ratio": 1.5}
        self.assertEqual(
            aggregate([row] * 45), {"completed": 45, "missing": 1, "passed": 45}
        )
        self.assertEqual(
            aggregate([], expected_tasks=2), {"completed": 0, "missing": 2, "passed": 0}
        )
        self.assertEqual(
            aggregate([row, None], expected_tasks=2), aggregate([row], expected_tasks=2)
        )

    def test_harbor_subset_with_filtered_failure(self):
        metric = UvScript("src/endlessperf/aggregate.py")
        row = {"reward": 1, "ratio": 2}
        with patch.dict(os.environ, ENDLESSPERF_EXPECTED_TASKS="2"):
            # Harbor sends only the successful trial when the second one crashed.
            self.assertEqual(
                metric.compute([row]), {"completed": 1, "missing": 1, "passed": 1}
            )
            # A scored, incorrect patch is a completed trial and counts in the score.
            self.assertEqual(
                metric.compute([row, {"reward": 0, "ratio": 0.5}]),
                {"completed": 2, "missing": 0, "passed": 1, "subset_score": 1000},
            )

    def test_invalid_task_count(self):
        for expected in (0, -1, 47):
            with self.subTest(expected=expected), self.assertRaises(ValueError):
                aggregate([], expected_tasks=expected)
        with self.assertRaises(ValueError):
            aggregate([{"reward": 1}] * 2, expected_tasks=1)
