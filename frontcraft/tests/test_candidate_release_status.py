import unittest

from evals.release_status import CANDIDATE_RELEASE_STATUS, validate_release_status


class CandidateReleaseStatusTests(unittest.TestCase):
    def test_current_release_state_is_explicitly_blocked(self):
        self.assertEqual(CANDIDATE_RELEASE_STATUS, {
            "providerHardCapVerified": False,
            "realCallApproved": False,
            "realModelCalls": 0,
            "realModelEvaluated": False,
            "formalReleaseApproved": False,
            "go": False,
        })
        self.assertTrue(validate_release_status(CANDIDATE_RELEASE_STATUS))

    def test_offline_or_self_reported_evidence_cannot_upgrade_release_state(self):
        for mutation in ({"providerHardCapVerified": True}, {"realCallApproved": True},
                         {"realModelCalls": 1}, {"realModelEvaluated": True},
                         {"formalReleaseApproved": True}, {"go": True},
                         {"providerHardCapVerified": "true"}, {"realModelCalls": True},
                         {"extra": "private"}):
            candidate = {**CANDIDATE_RELEASE_STATUS, **mutation}
            with self.subTest(mutation=mutation):
                self.assertFalse(validate_release_status(candidate))


if __name__ == "__main__":
    unittest.main()
