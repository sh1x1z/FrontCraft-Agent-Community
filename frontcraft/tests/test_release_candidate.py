import unittest

from engine.release_candidate import assess_release_candidate


def evidence(**changes):
    value = {
        "offline_tests_passed": True,
        "clean_checkout_passed": True,
        "provider_cap_verified": False,
        "real_call_approved": False,
        "public_evaluation_passed": False,
        "formal_release_approved": False,
    }
    value.update(changes)
    return value


class ReleaseCandidateTests(unittest.TestCase):
    def test_current_candidate_is_offline_ready_but_real_call_and_release_blocked(self):
        result = assess_release_candidate(evidence())
        self.assertEqual(result.statuses, (
            "offline-ready", "real-call-blocked", "release-blocked",
        ))
        self.assertEqual(result.overall, "NO-GO")
        self.assertIn("provider_cap_unverified", result.reasons)
        self.assertIn("formal_release_not_approved", result.reasons)

    def test_incomplete_offline_evidence_does_not_claim_offline_ready(self):
        result = assess_release_candidate(evidence(clean_checkout_passed=False))
        self.assertNotIn("offline-ready", result.statuses)
        self.assertIn("offline_evidence_incomplete", result.reasons)
        self.assertEqual(result.overall, "NO-GO")

    def test_verified_cap_does_not_replace_explicit_real_call_approval(self):
        result = assess_release_candidate(evidence(
            provider_cap_verified=True,
            public_evaluation_passed=True,
        ))
        self.assertIn("real-call-blocked", result.statuses)
        self.assertIn("release-blocked", result.statuses)
        self.assertIn("real_call_not_approved", result.reasons)

    def test_go_requires_every_independent_release_condition(self):
        result = assess_release_candidate(evidence(
            provider_cap_verified=True,
            real_call_approved=True,
            public_evaluation_passed=True,
            formal_release_approved=True,
        ))
        self.assertEqual(result.statuses, ("go",))
        self.assertEqual(result.overall, "GO")
        self.assertEqual(result.reasons, ())

    def test_evidence_shape_is_strict(self):
        with self.assertRaises(ValueError):
            assess_release_candidate({})
        invalid = evidence(provider_cap_verified=1)
        with self.assertRaises(ValueError):
            assess_release_candidate(invalid)
