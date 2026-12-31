"""Run with python parity/test_report.py in the pinned evaluation environment."""
import unittest

from report import harbor_reward


def trial(kind=None, reward=0):
    return dict(reward_valid=True, verifier_environment_mode="separate",
                exception_info={"exception_type": kind} if kind else None,
                verifier_result={"rewards": {"reward": reward}})


class RewardTests(unittest.TestCase):
    def test_verifier_decides_after_output_limit(self):
        for score in (0, 1):
            self.assertEqual(harbor_reward(trial("OutputTokenExceededError", score), "test"), score)

    def test_invalid_trials_still_fail(self):
        for row in (trial("ApiRateLimitError"), trial("VerifierTimeoutError"),
                    trial("UnknownFailure"), trial(reward=0.5), trial(reward=True),
                    dict(trial("OutputTokenExceededError"), reward_valid=False),
                    dict(trial(), verifier_environment_mode="shared")):
            with self.subTest(row=row), self.assertRaises(ValueError):
                harbor_reward(row, "test")


if __name__ == "__main__":
    unittest.main()
